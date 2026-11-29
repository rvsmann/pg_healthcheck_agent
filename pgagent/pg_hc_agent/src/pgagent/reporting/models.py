from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class Report:
    operation: str
    profile: str
    target: dict
    columns: list[str]
    rows: list[dict]
    title: str | None = None
    summary: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    duration_ms: int = 0
    formatters: dict[str, Callable[[Any], str]] = field(default_factory=dict)
    terminal_columns: list[str] | None = None  # narrower view for the terminal only
