import logging
from datetime import datetime, timezone
from typing import NoReturn

from google.api_core.exceptions import AlreadyExists, ResourceExhausted
from google.cloud.firestore import Client

from app.core.errors import ServiceUnavailableError
from app.core.security import AuthenticatedUser
from app.schemas.user import UserOut, UserUpsert

USERS = "users"
logger = logging.getLogger(__name__)


def _raise_profile_quota_error(exc: ResourceExhausted) -> NoReturn:
    logger.warning("Firestore quota exceeded while accessing a user profile")
    raise ServiceUnavailableError(
        "User profile storage is temporarily unavailable because its quota was exceeded.",
        code="firestore_quota_exceeded",
    ) from exc


def _out(data: dict, user: AuthenticatedUser) -> UserOut:
    # platform_role is taken from the verified token, never from Firestore or the client.
    return UserOut.model_validate({**data, "platform_role": user.platform_role})


def get_profile(db: Client, user: AuthenticatedUser) -> UserOut | None:
    try:
        snap = db.collection(USERS).document(user.uid).get()
    except ResourceExhausted as exc:
        _raise_profile_quota_error(exc)
    if not snap.exists:
        return None
    return _out(snap.to_dict(), user)


def upsert_profile(db: Client, user: AuthenticatedUser, payload: UserUpsert) -> tuple[UserOut, bool]:
    """Create the caller's profile, or refresh changed identity fields if it exists.

    Returns (profile, created). Document ID, uid and email come from the verified token.
    `create()` is atomic: it fails with AlreadyExists instead of overwriting, so
    created_at can never be reset by a second call.
    """
    ref = db.collection(USERS).document(user.uid)
    now = datetime.now(timezone.utc)
    data = {
        "uid": user.uid,
        "email": user.email,
        "display_name": payload.display_name or user.name,
        "created_at": now,
        "updated_at": now,
    }
    try:
        ref.create(data)
        return _out(data, user), True
    except ResourceExhausted as exc:
        _raise_profile_quota_error(exc)
    except AlreadyExists:
        try:
            snap = ref.get()
            existing = snap.to_dict()
            updates: dict = {}
            if existing.get("email") != user.email:
                updates["email"] = user.email
            if payload.display_name is not None and existing.get("display_name") != payload.display_name:
                updates["display_name"] = payload.display_name
            if updates:
                updates["updated_at"] = now
                ref.update(updates)
                existing.update(updates)
            return _out(existing, user), False
        except ResourceExhausted as exc:
            _raise_profile_quota_error(exc)
