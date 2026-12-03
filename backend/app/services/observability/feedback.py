"""Optional inputs for a future verified feedback or offline evaluation producer."""
from hashlib import sha256
from math import isfinite

from google.cloud.firestore import SERVER_TIMESTAMP

from app.core.errors import BadRequestError, NotFoundError
from .context import identifier
from .reporting import EVALUATIONS
from .store import FEEDBACK, TRACES

EVALUATION_FIELDS = ("recall_at_k", "precision_at_k", "ndcg_at_k", "answer_correctness",
                     "groundedness", "retrieval_relevance")


def _write(db, collection, request_id, business_id, producer_key, fields):
    if not all(identifier(value) for value in (request_id, business_id, producer_key)):
        raise BadRequestError("Invalid observation identifier.")
    snap = db.collection(TRACES).document(request_id).get()
    trace = snap.to_dict() if snap.exists else {}
    if trace.get("business_id") != business_id:
        raise NotFoundError("Request trace not found for this business.")
    doc_id = sha256(f"{request_id}:{producer_key}".encode()).hexdigest()
    db.collection(collection).document(doc_id).set({
        "request_id": request_id, "business_id": business_id, "agent_id": trace["agent_id"],
        "occurred_at": trace["occurred_at"], "expires_at": trace["expires_at"],
        "timestamp": SERVER_TIMESTAMP, **fields,
    })


def record_feedback(db, request_id, business_id, voter_key, rating):
    """The caller must provide a stable server-derived voter key from a verified session."""
    if rating not in ("up", "down"):
        raise BadRequestError("Use an up or down rating.")
    _write(db, FEEDBACK, request_id, business_id, voter_key, {"rating": rating})


def record_evaluation(db, request_id, business_id, evaluation_key, metrics):
    """Offline evaluator supplies normalized values. No prompts or judgments are stored."""
    if (not metrics or set(metrics) - set(EVALUATION_FIELDS)
            or any(type(value) not in (float, int) or not isfinite(value) or not 0 <= value <= 1
                   for value in metrics.values())):
        raise BadRequestError("Evaluation metrics must be recognized numbers between zero and one.")
    _write(db, EVALUATIONS, request_id, business_id, evaluation_key, metrics)
