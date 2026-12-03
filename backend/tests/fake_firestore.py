"""Minimal in-memory stand-in for google.cloud.firestore.Client, used ONLY by tests.

It implements just the surface the services use: collection/document/subcollection,
get/set/create/update, batch (applied atomically on commit), collection_group().where(filter=...)
and get_all(). The application itself always talks to real Cloud Firestore.
"""
import copy
import uuid
from datetime import datetime, timezone
from itertools import count
from types import SimpleNamespace

from google.api_core.exceptions import AlreadyExists, FailedPrecondition, NotFound
from google.cloud.firestore import Increment, Maximum, SERVER_TIMESTAMP


class FakeSnapshot:
    def __init__(self, ref, data):
        self.reference = ref
        self.id = ref.id
        self._data = copy.deepcopy(data)
        self.update_time = ref._db._version(ref.path) if data is not None else None

    @property
    def exists(self):
        return self._data is not None

    def to_dict(self):
        return copy.deepcopy(self._data) if self._data is not None else None


class FakeDocumentReference:
    def __init__(self, db, path):
        self._db, self.path = db, path

    def __eq__(self, other):
        return isinstance(other, FakeDocumentReference) and other.path == self.path

    def __hash__(self):
        return hash(self.path)

    @property
    def id(self):
        return self.path.split("/")[-1]

    @property
    def parent(self):
        return FakeCollectionReference(self._db, self.path.rsplit("/", 1)[0])

    def collection(self, name):
        return FakeCollectionReference(self._db, f"{self.path}/{name}")

    def get(self, transaction=None):
        return FakeSnapshot(self, self._db.docs.get(self.path))

    def set(self, data, merge=False):
        self._db._set(self.path, data, merge=merge)

    def create(self, data):
        self._db._create(self.path, data)

    def update(self, data):
        self._db._update(self.path, data)

    def delete(self):
        self._db.docs.pop(self.path, None)


class FakeQuery:
    def __init__(self, db, matcher, filters=(), orders=(), limit_count=None, cursor=None):
        self._db, self._matcher, self._filters = db, matcher, filters
        self._orders, self._limit_count = orders, limit_count
        self._cursor = cursor

    def where(self, *args, filter=None, **kwargs):
        assert filter is not None, "fake supports where(filter=FieldFilter(...)) only"
        return FakeQuery(
            self._db, self._matcher, self._filters + (filter,), self._orders, self._limit_count, self._cursor
        )

    def order_by(self, field_path, direction=None):
        return FakeQuery(
            self._db,
            self._matcher,
            self._filters,
            self._orders + ((field_path, direction),),
            self._limit_count,
            self._cursor,
        )

    def limit(self, count):
        return FakeQuery(self._db, self._matcher, self._filters, self._orders, count, self._cursor)

    def start_after(self, snapshot):
        return FakeQuery(self._db, self._matcher, self._filters, self._orders,
                         self._limit_count, snapshot)

    def select(self, fields):
        return self  # Projections do not affect filters, ordering or cursors in the fake.

    def count(self):
        return SimpleNamespace(get=lambda: [[SimpleNamespace(value=len(list(self.stream())))]])

    def get(self, transaction=None):
        return list(self.stream())

    def stream(self, transaction=None, **kwargs):
        matches = [
            (path, data)
            for path, data in list(self._db.docs.items())
            if self._matcher(path) and all(self._ok(f, data, path) for f in self._filters)
        ]
        orders = self._orders
        if orders and not any(field == "__name__" for field, _ in orders):
            orders = (*orders, ("__name__", orders[-1][1]))
        for field_path, direction in reversed(orders):
            matches.sort(
                key=lambda item: item[0] if field_path == "__name__" else item[1].get(field_path),
                reverse=str(direction).upper().endswith("DESCENDING"),
            )
        if self._cursor:
            anchor = self._cursor.to_dict()
            anchor_path = self._cursor.reference.path

            def after(item):
                path, data = item
                for field, direction in orders or (("__name__", None),):
                    left, right = (path, anchor_path) if field == "__name__" else (data.get(field), anchor.get(field))
                    if left != right:
                        return left < right if str(direction).upper().endswith("DESCENDING") else left > right
                return False

            matches = [item for item in matches if after(item)]
        if self._limit_count is not None:
            matches = matches[:self._limit_count]
        for path, data in matches:
            yield FakeSnapshot(FakeDocumentReference(self._db, path), data)

    @staticmethod
    def _ok(f, data, path):
        value = path if f.field_path == "__name__" else data.get(f.field_path)
        if f.op_string == "==":
            return value == f.value
        if value is None:
            return False
        try:
            if f.op_string == ">=":
                return value >= f.value
            if f.op_string == "<":
                return value < f.value
        except TypeError:
            return False
        raise AssertionError(f"Unsupported comparison {f.op_string}")


class FakeCollectionReference(FakeQuery):
    def __init__(self, db, path):
        self.path = path
        prefix, depth = path + "/", path.count("/") + 1
        super().__init__(db, lambda p: p.startswith(prefix) and p.count("/") == depth)

    @property
    def id(self):
        return self.path.split("/")[-1]

    @property
    def parent(self):
        return None if "/" not in self.path else FakeDocumentReference(self._db, self.path.rsplit("/", 1)[0])

    def document(self, doc_id=None):
        return FakeDocumentReference(self._db, f"{self.path}/{doc_id or uuid.uuid4().hex[:20]}")


class FakeBatch:
    def __init__(self, db):
        self._db, self._ops = db, []

    def set(self, ref, data, merge=False):
        self._ops.append(("merge" if merge else "set", ref.path, data))

    def create(self, ref, data):
        self._ops.append(("create", ref.path, data))

    def update(self, ref, data):
        self._ops.append(("update", ref.path, data))

    def delete(self, ref, option=None):
        self._ops.append(("delete", ref.path, option))

    def commit(self, **kwargs):
        snapshot = copy.deepcopy(self._db.docs)
        versions = self._db._versions.copy()
        try:
            for op, path, data in self._ops:
                if op == "delete":
                    if data is not None and (path not in self._db.docs or
                                             data.last_update_time != self._db._version(path)):
                        raise FailedPrecondition("Document version changed")
                    self._db.docs.pop(path, None)
                    self._db._versions.pop(path, None)
                else:
                    getattr(self._db, f"_{op}")(path, data)
        except Exception:
            self._db.docs = snapshot  # all-or-nothing
            self._db._versions = versions
            raise
        self._ops = []


class FakeTransaction:
    """Applies writes immediately (tests are single-threaded). The services read first,
    then write, so this behaves like a committed Firestore transaction."""

    def __init__(self, db):
        self._db = db

    def set(self, ref, data):
        self._db._set(ref.path, data)

    def create(self, ref, data):
        self._db._create(ref.path, data)

    def update(self, ref, data):
        self._db._update(ref.path, data)

    def delete(self, ref):
        self._db.docs.pop(ref.path, None)


class FakeFirestore:
    def __init__(self):
        self.docs: dict[str, dict] = {}
        self._versions = {}
        self._clock = count(1)

    def _version(self, path):
        if path not in self._versions:
            self._versions[path] = next(self._clock)
        return self._versions[path]

    def write_option(self, *, last_update_time):
        return SimpleNamespace(last_update_time=last_update_time)

    def _set(self, path, data, merge=False):
        self.docs[path] = self._materialize(data, self.docs.get(path, {}) if merge else {})
        self._versions[path] = next(self._clock)

    def _merge(self, path, data):
        self._set(path, data, merge=True)

    @classmethod
    def _materialize(cls, data, previous):
        result = copy.deepcopy(previous)
        for field, value in data.items():
            if value is SERVER_TIMESTAMP:
                result[field] = datetime.now(timezone.utc)
            elif isinstance(value, Increment):
                result[field] = result.get(field, 0) + value.value
            elif isinstance(value, Maximum):
                result[field] = max(result.get(field, value.value), value.value)
            elif isinstance(value, dict):
                result[field] = cls._materialize(value, result.get(field, {}))
            else:
                result[field] = copy.deepcopy(value)
        return result

    def _create(self, path, data):
        if path in self.docs:
            raise AlreadyExists("document already exists")
        self._set(path, data)

    def _update(self, path, data):
        if path not in self.docs:
            raise NotFound("document not found")
        self.docs[path].update(copy.deepcopy(data))
        self._versions[path] = next(self._clock)

    def collection(self, name):
        return FakeCollectionReference(self, name)

    def collection_group(self, name):
        def matcher(path):
            parts = path.split("/")
            return len(parts) % 2 == 0 and parts[-2] == name
        return FakeQuery(self, matcher)

    def batch(self):
        return FakeBatch(self)

    def transaction(self):
        return FakeTransaction(self)

    def get_all(self, refs, transaction=None):
        for ref in refs:
            yield ref.get(transaction=transaction)
