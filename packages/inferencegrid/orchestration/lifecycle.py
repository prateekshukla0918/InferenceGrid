from enum import StrEnum

from inferencegrid.errors import ServiceError


class WorkflowState(StrEnum):
    CREATED = "CREATED"
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    CANCELLING = "CANCELLING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class TaskState(StrEnum):
    PENDING = "PENDING"
    READY = "READY"
    RUNNING = "RUNNING"
    RETRY_WAIT = "RETRY_WAIT"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    SKIPPED = "SKIPPED"


class AttemptState(StrEnum):
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    TIMED_OUT = "TIMED_OUT"
    LOST = "LOST"
    CANCELLED = "CANCELLED"


def require_draft(state: str) -> None:
    # Draft edits never transition the run. Execution admission belongs to Phase 3.
    if state != WorkflowState.CREATED:
        raise ServiceError(409, "INVALID_TRANSITION", "Only unstarted drafts can be changed.")


# Only lease loss can enter RETRY_WAIT, with immediate bounded reissue.
WORKFLOW_EDGES = {
    "CREATED": {"QUEUED", "CANCELLING"},
    "QUEUED": {"RUNNING", "CANCELLING", "FAILED"},
    "RUNNING": {"CANCELLING", "COMPLETED", "FAILED"},
    "CANCELLING": {"CANCELLED"},
}
TASK_EDGES = {
    "PENDING": {"READY", "SKIPPED", "CANCELLED"},
    "READY": {"RUNNING", "CANCELLED"},
    "RUNNING": {"SUCCEEDED", "FAILED", "CANCELLED", "RETRY_WAIT"},
    "RETRY_WAIT": {"READY"},
}
ATTEMPT_EDGES = {"RUNNING": {"SUCCEEDED", "FAILED", "TIMED_OUT", "CANCELLED", "LOST"}}
TERMINAL = frozenset(("COMPLETED", "FAILED", "CANCELLED"))


def check(edges: dict[str, set[str]], before: str, after: str) -> None:
    if after not in edges.get(before, set()):
        raise ServiceError(
            409, "INVALID_TRANSITION", "The requested transition is no longer valid."
        )
