from enum import Enum
from typing import Any

from pydantic import BaseModel


class Status(str, Enum):
    PASS = "PASS"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"
    UNKNOWN = "UNKNOWN"


SEVERITY = {
    Status.PASS: "INFO",
    Status.WARNING: "MEDIUM",
    Status.CRITICAL: "HIGH",
    Status.UNKNOWN: "LOW",
}


class CheckResult(BaseModel):
    check_name: str
    status: Status
    severity: str
    observed_value: float | int | str | None = None
    threshold: float | int | None = None            # warning threshold
    critical_threshold: float | int | None = None
    unit: str | None = None
    message: str
    recommended_action: str | None = None
    details: list[dict[str, Any]] = []
