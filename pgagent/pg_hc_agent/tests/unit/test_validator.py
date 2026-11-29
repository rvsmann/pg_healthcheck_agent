import pytest

from pgagent.config.models import QueryConfig
from pgagent.exceptions import SQLValidationError
from pgagent.query.validator import SQLPolicy, validate_sql

POLICY = SQLPolicy.from_config(QueryConfig())

OK = [
    "SELECT 1",
    "SELECT current_database(), current_user, version()",
    "SELECT datname, pg_size_pretty(pg_database_size(datname)) FROM pg_database ORDER BY 1",
    "WITH t AS (SELECT relname FROM pg_class) SELECT count(*) FROM t",
    "SELECT 1 UNION SELECT 2",
    "SELECT * FROM pg_stat_activity WHERE state = 'active' AND query LIKE '%foo%';",
    "SELECT count(*), max(n_dead_tup) FROM pg_stat_user_tables",
    "SELECT coalesce(a, 0)::int FROM (SELECT 1 AS a) x",
]
BAD = [
    "",
    "INSERT INTO t VALUES (1)",
    "UPDATE t SET a = 1",
    "DELETE FROM t",
    "DROP TABLE t",
    "CREATE TABLE t (a int)",
    "TRUNCATE t",
    "VACUUM",
    "SET statement_timeout = 0",
    "BEGIN",
    "COMMIT",
    "COPY t TO '/tmp/x'",
    "EXPLAIN ANALYZE SELECT 1",
    "SELECT 1; DROP TABLE t",
    "SELECT 1; SELECT 2",
    "SELECT * INTO newt FROM t",
    "SELECT * FROM t FOR UPDATE",
    "WITH d AS (DELETE FROM t RETURNING *) SELECT * FROM d",
    "SELECT pg_sleep(10)",
    "SELECT pg_catalog.set_config('statement_timeout','0',false)",
    "SELECT pg_read_file('/etc/passwd')",
    "SELECT * FROM pg_ls_dir('/')",
    "SELECT lo_import('/etc/passwd')",
    "SELECT nextval('s')",
    "SELECT pg_terminate_backend(1)",
    "SELECT some_user_function(1)",
    "SELECT * FROM pg_authid",
    "SELECT * FROM pg_catalog.pg_shadow",
    "SELECT query_to_xml('select 1', true, true, '')",
    "SELECT dblink('x','select 1')",
    "SELECT FROM WHERE",
]


@pytest.mark.parametrize("sql", OK)
def test_allowed(sql):
    assert validate_sql(sql, POLICY).sql


@pytest.mark.parametrize("sql", BAD)
def test_rejected(sql):
    with pytest.raises(SQLValidationError):
        validate_sql(sql, POLICY)


def test_extra_allowed_function():
    with pytest.raises(SQLValidationError):
        validate_sql("SELECT my_func(1)", POLICY)
    p = SQLPolicy.from_config(QueryConfig(extra_allowed_functions=["My_Func"]))
    assert validate_sql("SELECT my_func(1)", p)


def test_blocklist_beats_extra_allow():
    p = SQLPolicy.from_config(QueryConfig(extra_allowed_functions=["pg_sleep"]))
    with pytest.raises(SQLValidationError):
        validate_sql("SELECT pg_sleep(1)", p)


def test_trailing_semicolon_stripped():
    assert validate_sql("SELECT 1;", POLICY).sql == "SELECT 1"
