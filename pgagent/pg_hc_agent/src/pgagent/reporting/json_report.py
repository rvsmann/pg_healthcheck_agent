import json
from datetime import datetime, timezone

from pgagent import __version__
from pgagent.reporting.models import Report


def build_payload(report: Report) -> dict:
    t = report.target
    return {
        "agent_version": __version__,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "operation": report.operation,
        "target_profile": report.profile,
        "database": t.get("database"),
        "postgresql_version": t.get("server_version"),
        "target": t,
        "summary": report.summary,
        "results": report.rows,
        "warnings": report.warnings,
        "errors": report.errors,
        "execution_duration_ms": report.duration_ms,
    }


def render_json(report: Report) -> str:
    return json.dumps(build_payload(report), indent=2, default=str)
