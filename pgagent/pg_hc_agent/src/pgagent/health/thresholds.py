from pgagent.health.models import SEVERITY, CheckResult, Status


def evaluate(value, warn, crit) -> Status:
    """Higher is worse. None value -> UNKNOWN."""
    if value is None:
        return Status.UNKNOWN
    if crit is not None and value >= crit:
        return Status.CRITICAL
    if warn is not None and value >= warn:
        return Status.WARNING
    return Status.PASS


def make_result(
    name: str,
    status: Status,
    message: str,
    *,
    observed=None,
    warn=None,
    crit=None,
    unit: str | None = None,
    action: str | None = None,
    details: list[dict] | None = None,
) -> CheckResult:
    return CheckResult(
        check_name=name,
        status=status,
        severity=SEVERITY[status],
        observed_value=observed,
        threshold=warn,
        critical_threshold=crit,
        unit=unit,
        message=message,
        recommended_action=action if status != Status.PASS else None,
        details=details or [],
    )
