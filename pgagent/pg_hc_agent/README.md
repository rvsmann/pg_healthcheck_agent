# pgagent: PostgreSQL Health Check CLI Agent

Python CLI implementing the Technical Design Document (TDD v1.0). It runs on the
AlmaLinux PostgreSQL server, supports multiple connection profiles (one target per
invocation), and uses a separate Ollama server for optional AI features.
Database operations never depend on the AI server.

## Install (AlmaLinux 9/10)

```bash
sudo dnf install -y python3.11 python3.11-pip          # AlmaLinux 9 ships 3.9 by default
sudo useradd --system --create-home --shell /bin/bash pgagent
sudo -u pgagent -i
python3.11 -m venv ~/venv && source ~/venv/bin/activate
pip install -r requirements.lock && pip install --no-deps .   # pinned, tested versions
sudo install -d -o pgagent -m 750 /var/log/pgagent             # run as root
mkdir -p ~/.config/pgagent && cp config/profiles.yaml ~/.config/pgagent/
```

Passwords come only from environment variables named by `password_env`
(e.g. `PGAGENT_STAGING_PASSWORD`), never from the YAML. For the local Unix-socket
profile you can use peer authentication (omit `password_env`) via a `pg_ident` map.

## Database role (least privilege)

```sql
CREATE ROLE pgagent_reader LOGIN;                 -- add PASSWORD for TCP profiles
ALTER ROLE pgagent_reader SET default_transaction_read_only = on;
GRANT pg_monitor TO pgagent_reader;               -- stats views, pg_stat_activity text, settings
GRANT CONNECT ON DATABASE postgres TO pgagent_reader;
-- Exact counts / manual SQL on application tables also need SELECT there:
-- GRANT USAGE ON SCHEMA app TO pgagent_reader; GRANT SELECT ON ALL TABLES IN SCHEMA app TO pgagent_reader;
```

## Usage

```bash
pgagent profiles
pgagent version   [--profile local_pg]
pgagent databases --profile local_pg
pgagent schemas   [--include-system]
pgagent tables    [--schema public] [--include-partitions]   # ESTIMATED rows
pgagent count public.orders sales.invoices [--yes]           # exact COUNT(*), explicit
pgagent health    --profile staging_pg [--check dead_tuples] [--explain]
pgagent query "SELECT datname, pg_size_pretty(pg_database_size(datname)) FROM pg_database"
pgagent ask "ten largest tables" --profile local_pg          # AI SQL + mandatory approval
pgagent ai-check
```

Common options: `--config/-c`, `--profile/-p`, `--output/-o table|json|csv`, `--file/-f`
(report written with mode 0600). Profile precedence: `--profile`, `$PGAGENT_PROFILE`,
`default_profile`; otherwise a clear error. The agent never switches profiles silently.
Config search: `--config`, `$PGAGENT_CONFIG`, `./config/profiles.yaml`,
`~/.config/pgagent/profiles.yaml`, `/etc/pgagent/profiles.yaml`.
Env overrides: `PGAGENT_OLLAMA_URL`, `PGAGENT_OLLAMA_MODEL`, `PGAGENT_LOG_LEVEL`, `PGAGENT_LOG_DIR`.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Success (also: AI SQL rejected by the user, nothing executed) |
| 1 | General error |
| 2 | Invalid arguments / configuration |
| 3 | PostgreSQL connection failure |
| 4 | SQL validation failure (or approval missing) |
| 5 | Query execution failure (incl. timeouts, failed exact counts) |
| 6 | AI service failure (`ask`, `ai-check`) |
| 7 | Health check completed with CRITICAL findings |

`health --explain` treats an AI failure as a warning only; the health result and its exit code are unchanged.

## Health checks

`connection_usage`, `long_running_queries`, `blocking_sessions`, `idle_in_transaction`,
`dead_tuples`, `table_statistics` (never runs ANALYZE), `replication` (primary or standby;
not-configured is PASS), `database_size`, `version_status`. Thresholds are in `health:`.
Per-table checks read statistics of the profile's database only. `supported_major_versions`
is a maintained policy list: verify it against postgresql.org/support/versioning.

## Safety model

1. Every connection sets `default_transaction_read_only=on`, statement and idle-in-transaction timeouts; user SQL additionally runs in `SET TRANSACTION READ ONLY` with a per-transaction timeout.
2. SQL is parsed with SQLGlot (PostgreSQL dialect): one statement, SELECT/set-operations only, no DML/DDL/admin/session/transaction nodes anywhere (including writable CTEs, `SELECT INTO`, `FOR UPDATE`), function allow-list plus a deny-list that always wins, sensitive catalogs blocked.
3. AI SQL is untrusted: validated, displayed with profile/database/timeout/row cap, and executed only after an explicit `y`. Approval is bound to the SQL hash; any change invalidates it. Non-interactive stdin means rejection. There is no `--yes` for AI SQL.
4. Row cap uses a server-side cursor (fetch `max_rows+1`), so SQL is never rewritten with `LIMIT`; truncation is reported. The cap limits data returned, not work done by PostgreSQL.
5. Credentials are never printed, logged (redaction filter), put in JSON reports, or sent to the model. Health data sent for `--explain` has SQL text stripped.

Limits to be aware of: the validator parses with SQLGlot, which can differ from PostgreSQL's own parser, so the read-only role, read-only transactions and timeouts remain the real enforcement layers. Use a role with no write privileges. Allowing user-defined functions is deliberately unsupported in this release.

## Tests

```bash
pip install -e ".[dev]" && pytest                        # unit + security
PGAGENT_TEST_CONFIG=config/profiles.yaml PGAGENT_TEST_PROFILE=local_pg pytest tests/integration
```

Layout follows TDD section 4 (`cli/`, `config/`, `database/`, `health/`, `query/`, `ai/`, `reporting/`).
