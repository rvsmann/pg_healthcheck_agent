"""The nine initial health checks (TDD 9.3). Read-only catalog / statistics queries."""
from dataclasses import dataclass
from typing import Callable

import psycopg

from pgagent.config.models import HealthConfig
from pgagent.health.models import CheckResult, Status
from pgagent.health.thresholds import evaluate, make_result

LIMIT = 20


@dataclass(frozen=True)
class HealthContext:
    version_num: int
    major: int
    server_version: str


def _fmt(n: float) -> str:
    return f"{n:,.1f}".rstrip("0").rstrip(".")


# 1 ------------------------------------------------------------------------
def check_connection_usage(conn, cfg: HealthConfig, ctx: HealthContext) -> CheckResult:
    r = conn.execute(
        """
        SELECT (SELECT count(*) FROM pg_stat_activity
                 WHERE backend_type IN ('client backend','walsender'))::int AS current,
               current_setting('max_connections')::int AS maximum
        """
    ).fetchone()
    pct = round(r["current"] * 100.0 / r["maximum"], 1)
    status = evaluate(pct, cfg.connection_warning_pct, cfg.connection_critical_pct)
    return make_result(
        "connection_usage", status,
        f"{r['current']} of {r['maximum']} connections in use ({pct}%).",
        observed=pct, warn=cfg.connection_warning_pct, crit=cfg.connection_critical_pct,
        unit="percent", action="Review active sessions and connection pooling.",
        details=[dict(r)],
    )


# 2 ------------------------------------------------------------------------
def check_long_running_queries(conn, cfg, ctx) -> CheckResult:
    rows = conn.execute(
        """
        SELECT pid, usename, datname, application_name,
               EXTRACT(EPOCH FROM (now() - query_start))::float AS duration_s,
               left(query, 200) AS query
        FROM pg_stat_activity
        WHERE state = 'active' AND backend_type = 'client backend'
          AND pid <> pg_backend_pid() AND query_start IS NOT NULL
          AND now() - query_start > make_interval(secs => %s)
        ORDER BY duration_s DESC LIMIT %s
        """,
        (float(cfg.long_query_warning_s), LIMIT),
    ).fetchall()
    worst = max((r["duration_s"] for r in rows), default=0.0)
    status = evaluate(worst, cfg.long_query_warning_s, cfg.long_query_critical_s) if rows else Status.PASS
    msg = (f"{len(rows)} active quer{'y' if len(rows)==1 else 'ies'} running longer than "
           f"{_fmt(cfg.long_query_warning_s)} s; longest {_fmt(worst)} s."
           if rows else f"No active queries longer than {_fmt(cfg.long_query_warning_s)} s.")
    return make_result(
        "long_running_queries", status, msg, observed=round(worst, 1),
        warn=cfg.long_query_warning_s, crit=cfg.long_query_critical_s, unit="seconds",
        action="Inspect the listed sessions; consider tuning, or cancelling with pg_cancel_backend().",
        details=rows,
    )


# 3 ------------------------------------------------------------------------
def check_blocking_sessions(conn, cfg, ctx) -> CheckResult:
    rows = conn.execute(
        """
        SELECT a.pid AS blocked_pid, blk.pid AS blocking_pid,
               a.wait_event_type, a.wait_event,
               EXTRACT(EPOCH FROM (now() - a.query_start))::float AS duration_s,
               a.application_name, a.datname,
               left(a.query, 200) AS query
        FROM pg_stat_activity a
        CROSS JOIN LATERAL unnest(pg_blocking_pids(a.pid)) AS blk(pid)
        WHERE a.backend_type = 'client backend'
        ORDER BY duration_s DESC NULLS LAST LIMIT %s
        """,
        (LIMIT,),
    ).fetchall()
    if not rows:
        return make_result("blocking_sessions", Status.PASS, "No blocked sessions.",
                           observed=0, warn=cfg.blocked_warning_s,
                           crit=cfg.blocked_critical_s, unit="seconds")
    worst = max((r["duration_s"] or 0.0) for r in rows)
    status = evaluate(worst, cfg.blocked_warning_s, cfg.blocked_critical_s)
    return make_result(
        "blocking_sessions", status,
        f"{len(rows)} blocked session(s); longest wait {_fmt(worst)} s.",
        observed=round(worst, 1), warn=cfg.blocked_warning_s, crit=cfg.blocked_critical_s,
        unit="seconds",
        action="Identify the blocking PID(s) and resolve the lock holder (commit, rollback or terminate).",
        details=rows,
    )


# 4 ------------------------------------------------------------------------
def check_idle_in_transaction(conn, cfg, ctx) -> CheckResult:
    rows = conn.execute(
        """
        SELECT pid, usename, datname, application_name, state,
               EXTRACT(EPOCH FROM (now() - xact_start))::float AS duration_s
        FROM pg_stat_activity
        WHERE state IN ('idle in transaction', 'idle in transaction (aborted)')
          AND pid <> pg_backend_pid() AND xact_start IS NOT NULL
        ORDER BY duration_s DESC LIMIT %s
        """,
        (LIMIT,),
    ).fetchall()
    worst = max((r["duration_s"] for r in rows), default=0.0)
    status = evaluate(worst, cfg.idle_in_tx_warning_s, cfg.idle_in_tx_critical_s)
    msg = (f"{len(rows)} idle-in-transaction session(s); longest {_fmt(worst)} s."
           if rows else "No idle-in-transaction sessions.")
    return make_result(
        "idle_in_transaction", status, msg, observed=round(worst, 1),
        warn=cfg.idle_in_tx_warning_s, crit=cfg.idle_in_tx_critical_s, unit="seconds",
        action="Fix the application to commit/rollback promptly; consider idle_in_transaction_session_timeout.",
        details=rows,
    )


# 5 ------------------------------------------------------------------------
def check_dead_tuples(conn, cfg, ctx) -> CheckResult:
    rows = conn.execute(
        """
        SELECT schemaname, relname, n_live_tup, n_dead_tup,
               round((100.0 * n_dead_tup / NULLIF(n_live_tup + n_dead_tup, 0))::numeric, 1)::float AS dead_pct,
               last_autovacuum, last_vacuum
        FROM pg_stat_user_tables
        WHERE n_dead_tup >= %s
        ORDER BY n_dead_tup DESC LIMIT %s
        """,
        (cfg.dead_tuple_min_count, LIMIT),
    ).fetchall()
    worst = max((r["dead_pct"] or 0.0 for r in rows), default=0.0)
    status = evaluate(worst, cfg.dead_tuple_warning_pct, cfg.dead_tuple_critical_pct)
    msg = (f"{len(rows)} table(s) with at least {cfg.dead_tuple_min_count:,} dead tuples; "
           f"highest dead ratio {_fmt(worst)}%."
           if rows else f"No tables with {cfg.dead_tuple_min_count:,}+ dead tuples.")
    return make_result(
        "dead_tuples", status, msg, observed=worst,
        warn=cfg.dead_tuple_warning_pct, crit=cfg.dead_tuple_critical_pct, unit="percent",
        action="Check autovacuum activity and settings; consider a manual VACUUM (ANALYZE) for the listed tables.",
        details=rows,
    )


# 6 ------------------------------------------------------------------------
def check_table_statistics(conn, cfg, ctx) -> CheckResult:
    rows = conn.execute(
        """
        SELECT schemaname, relname, n_live_tup, n_mod_since_analyze,
               last_analyze, last_autoanalyze
        FROM pg_stat_user_tables
        WHERE (COALESCE(last_analyze, last_autoanalyze) IS NULL AND n_live_tup > 0)
           OR n_mod_since_analyze >= GREATEST(%(m)s::float8, %(r)s::float8 * n_live_tup)
        ORDER BY n_mod_since_analyze DESC LIMIT %(l)s
        """,
        {"m": cfg.stale_stats_min_modifications, "r": cfg.stale_stats_ratio, "l": LIMIT},
    ).fetchall()
    status = Status.WARNING if rows else Status.PASS
    msg = (f"{len(rows)} table(s) may need ANALYZE (never analyzed or heavily modified)."
           if rows else "Table statistics look current.")
    return make_result(
        "table_statistics", status, msg, observed=len(rows), warn=1, unit="tables",
        action="Run ANALYZE on the listed tables (the agent never does this automatically).",
        details=rows,
    )


# 7 ------------------------------------------------------------------------
def check_replication(conn, cfg, ctx) -> CheckResult:
    in_recovery = conn.execute("SELECT pg_is_in_recovery() AS r").fetchone()["r"]
    action = "Investigate network, replica load and WAL replay on the standby."
    if in_recovery:
        r = conn.execute(
            """
            SELECT EXTRACT(EPOCH FROM (now() - pg_last_xact_replay_timestamp()))::float AS lag_s,
                   pg_is_wal_replay_paused() AS paused
            """
        ).fetchone()
        lag = r["lag_s"]
        status = evaluate(lag, cfg.replication_lag_warning_s, cfg.replication_lag_critical_s)
        if status == Status.UNKNOWN:
            return make_result("replication", Status.UNKNOWN,
                               "Standby: no replayed transaction yet, lag unavailable.", details=[dict(r)])
        if r["paused"] and status == Status.PASS:
            status = Status.WARNING
        return make_result(
            "replication", status,
            f"Standby; replay lag {_fmt(lag)} s{' (replay PAUSED)' if r['paused'] else ''}. "
            "Lag can look inflated if the primary is idle.",
            observed=round(lag, 1), warn=cfg.replication_lag_warning_s,
            crit=cfg.replication_lag_critical_s, unit="seconds", action=action, details=[dict(r)],
        )
    rows = conn.execute(
        """
        SELECT client_addr::text AS client_addr, application_name, state, sync_state,
               EXTRACT(EPOCH FROM replay_lag)::float AS replay_lag_s,
               pg_wal_lsn_diff(pg_current_wal_lsn(), replay_lsn)::bigint AS replay_lag_bytes
        FROM pg_stat_replication
        """
    ).fetchall()
    if not rows:
        return make_result("replication", Status.PASS,
                           "Primary with no streaming replicas connected (replication not in use).")
    worst = max((r["replay_lag_s"] or 0.0) for r in rows)
    status = evaluate(worst, cfg.replication_lag_warning_s, cfg.replication_lag_critical_s)
    bad_state = [r for r in rows if r["state"] != "streaming"]
    if bad_state and status == Status.PASS:
        status = Status.WARNING
    return make_result(
        "replication", status,
        f"Primary with {len(rows)} replica(s); worst replay lag {_fmt(worst)} s"
        f"{'; some replicas not streaming' if bad_state else ''}.",
        observed=round(worst, 1), warn=cfg.replication_lag_warning_s,
        crit=cfg.replication_lag_critical_s, unit="seconds", action=action, details=rows,
    )


# 8 ------------------------------------------------------------------------
def check_database_size(conn, cfg, ctx) -> CheckResult:
    rows = conn.execute(
        """
        SELECT datname, pg_database_size(datname)::bigint AS size_bytes
        FROM pg_database
        WHERE datallowconn AND NOT datistemplate AND has_database_privilege(datname, 'CONNECT')
        ORDER BY size_bytes DESC
        """
    ).fetchall()
    if not rows:
        return make_result("database_size", Status.UNKNOWN, "No database sizes visible to this role.")
    top = rows[0]
    gb = round(top["size_bytes"] / 1024**3, 2)
    status = evaluate(gb, cfg.database_size_warning_gb, cfg.database_size_critical_gb)
    return make_result(
        "database_size", status,
        f"Largest database '{top['datname']}' is {gb:.2f} GB ({len(rows)} database(s) checked).",
        observed=gb, warn=cfg.database_size_warning_gb, crit=cfg.database_size_critical_gb,
        unit="GB", action="Review growth, retention and capacity planning.", details=rows,
    )


# 9 ------------------------------------------------------------------------
def check_version_status(conn, cfg, ctx) -> CheckResult:
    supported = sorted(cfg.supported_major_versions)
    detail = [{"server_version": ctx.server_version, "supported_majors": supported}]
    if not supported:
        return make_result("version_status", Status.UNKNOWN,
                           f"PostgreSQL {ctx.server_version}; no version policy configured.", details=detail)
    if ctx.major in supported:
        return make_result("version_status", Status.PASS,
                           f"PostgreSQL {ctx.server_version} (major {ctx.major}) is in the supported list.",
                           observed=ctx.server_version.split()[0], details=detail)
    if ctx.major < supported[0]:
        return make_result("version_status", Status.WARNING,
                           f"PostgreSQL major {ctx.major} is older than the oldest supported major "
                           f"({supported[0]}) in the version policy.",
                           observed=ctx.server_version.split()[0],
                           action="Plan an upgrade to a supported major version.", details=detail)
    return make_result("version_status", Status.UNKNOWN,
                       f"PostgreSQL major {ctx.major} is newer than the version policy covers; "
                       "update health.supported_major_versions.",
                       observed=ctx.server_version.split()[0], details=detail)


CHECKS: dict[str, Callable[[psycopg.Connection, HealthConfig, HealthContext], CheckResult]] = {
    "connection_usage": check_connection_usage,
    "long_running_queries": check_long_running_queries,
    "blocking_sessions": check_blocking_sessions,
    "idle_in_transaction": check_idle_in_transaction,
    "dead_tuples": check_dead_tuples,
    "table_statistics": check_table_statistics,
    "replication": check_replication,
    "database_size": check_database_size,
    "version_status": check_version_status,
}
