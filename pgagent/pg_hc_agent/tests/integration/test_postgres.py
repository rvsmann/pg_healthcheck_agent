"""Run with PGAGENT_TEST_CONFIG=/path/profiles.yaml PGAGENT_TEST_PROFILE=name pytest tests/integration"""
import os

import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("PGAGENT_TEST_CONFIG"), reason="PGAGENT_TEST_CONFIG not set"
)

from pathlib import Path

from pgagent.cli.session import session
from pgagent.config.models import QueryConfig
from pgagent.database import inventory as inv
from pgagent.exceptions import ApprovalError, QueryExecutionError
from pgagent.health.checks import HealthContext
from pgagent.health.engine import run_checks
from pgagent.query.executor import execute
from pgagent.query.validator import SQLPolicy, validate_sql


@pytest.fixture()
def s():
    with session(Path(os.environ["PGAGENT_TEST_CONFIG"]), os.environ.get("PGAGENT_TEST_PROFILE")) as sess:
        yield sess


def test_inventory(s):
    assert inv.get_version(s.conn).major >= 12
    assert any(not d["is_template"] for d in inv.list_databases(s.conn))
    inv.list_schemas(s.conn)
    inv.list_tables(s.conn)


def test_health_all_checks_return(s):
    v = inv.get_version(s.conn)
    res = run_checks(s.conn, s.settings.health, HealthContext(v.version_num, v.major, v.server_version))
    assert len(res) == 9


def test_readonly_and_truncation(s):
    pol = SQLPolicy.from_config(QueryConfig())
    r = execute(s.conn, validate_sql("SELECT generate_series(1, 50) AS n", pol), timeout_ms=5000, max_rows=10)
    assert r.truncated and r.row_count == 10
    with pytest.raises(QueryExecutionError):
        execute(s.conn, validate_sql("SELECT count(*) FROM generate_series(1, 100000000000)", pol),
                timeout_ms=300, max_rows=10)
