import logging

import psycopg

from pgagent.config.models import HealthConfig
from pgagent.health.checks import CHECKS, HealthContext
from pgagent.health.models import CheckResult, Status
from pgagent.health.thresholds import make_result

log = logging.getLogger("pgagent.health")


def run_checks(
    conn: psycopg.Connection,
    cfg: HealthConfig,
    ctx: HealthContext,
    only: list[str] | None = None,
) -> list[CheckResult]:
    names = only or list(CHECKS)
    results: list[CheckResult] = []
    for name in names:
        try:
            results.append(CHECKS[name](conn, cfg, ctx))
        except psycopg.Error as exc:
            reason = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
            log.warning("check %s failed: %s", name, reason)
            results.append(
                make_result(
                    name, Status.UNKNOWN,
                    f"Check could not be completed: {reason}",
                    action="Verify the role has pg_monitor (or equivalent) privileges.",
                )
            )
    return results


def summarize(results: list[CheckResult]) -> dict[str, int]:
    out = {s.value: 0 for s in Status}
    for r in results:
        out[r.status.value] += 1
    return out
