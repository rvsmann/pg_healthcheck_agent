import pytest

from pgagent.exceptions import ApprovalError
from pgagent.query.approval import Approval, sql_digest
from pgagent.query.executor import execute
from pgagent.query.validator import ValidatedSQL


def test_no_approval_means_no_execution():
    # conn=None proves the check happens before any database access
    with pytest.raises(ApprovalError):
        execute(None, ValidatedSQL("SELECT 1"), timeout_ms=1000, max_rows=10, require_approval=True)


def test_modified_sql_invalidates_approval():
    approved = Approval(sql_digest("SELECT 1"), "p", "d")
    with pytest.raises(ApprovalError):
        execute(None, ValidatedSQL("SELECT 2"), timeout_ms=1000, max_rows=10,
                approval=approved, require_approval=True)


def test_redaction():
    import logging
    from pgagent.logging_config import RedactFilter
    rec = logging.LogRecord("x", logging.INFO, "", 0, "connecting password=hunter2 ok", (), None)
    RedactFilter().filter(rec)
    assert "hunter2" not in rec.msg
