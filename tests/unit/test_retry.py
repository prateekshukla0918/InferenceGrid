from datetime import UTC, datetime, timedelta

from inferencegrid.orchestration.retry import RetryPolicy, classify


def test_only_known_safe_failures_retry_within_limits() -> None:
    policy = RetryPolicy(max_attempts=5, max_delay_seconds=5)
    now = datetime.now(UTC)
    end = now + timedelta(seconds=60)
    for ordinal, ceiling in enumerate((2, 4, 5, 5), 1):
        due, reason = policy.schedule("NETWORK_FAILURE", ordinal, now, end)
        assert due and reason is None and 0.8 * ceiling <= (due - now).total_seconds() <= ceiling
    assert policy.schedule("NETWORK_FAILURE", 5, now, end) == (None, "ATTEMPT_LIMIT")
    assert policy.schedule("PROVIDER_UNAVAILABLE", 1, now, now + timedelta(seconds=1)) == (
        None,
        "DEADLINE",
    )
    assert policy.schedule("PROVIDER_UNAVAILABLE", 1, now, end, budget_exhausted=True) == (
        None,
        "TOKEN_BUDGET",
    )
    for code in ("INVALID_RESULT", "AGENT_DENIED", "UNKNOWN_EFFECT", "UNSUPPORTED_CAPABILITY"):
        assert classify(code) == "permanent" and policy.schedule(code, 1, now, end)[0] is None
    for code in ("OWNER_CANCELLED", "TOKEN_BUDGET", "DEADLINE_EXCEEDED"):
        assert classify(code) == "termination" and policy.schedule(code, 1, now, end)[0] is None
    assert policy.schedule("PROVIDER_TIMEOUT", 1, now, end) == (None, "UNCERTAIN_PROVIDER_OUTCOME")
