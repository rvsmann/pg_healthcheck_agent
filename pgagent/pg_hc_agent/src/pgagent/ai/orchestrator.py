"""AI orchestration (TDD 11). Model output is untrusted and always validated."""
import json
import logging
import re

import psycopg
from pydantic import BaseModel, ValidationError

from pgagent.ai import prompts
from pgagent.ai.ollama_client import OllamaClient
from pgagent.config.models import Settings
from pgagent.database import inventory
from pgagent.database.connection import TargetInfo
from pgagent.exceptions import AIServiceError, PgAgentError
from pgagent.health.models import CheckResult
from pgagent.query.validator import SQLPolicy, ValidatedSQL, validate_sql

log = logging.getLogger("pgagent.ai")

MAX_SCHEMA_CHARS = 24_000


class SQLProposal(BaseModel):
    sql: str = ""
    explanation: str = ""
    assumptions: list[str] = []


def _strip_fences(text: str) -> str:
    text = text.strip()
    m = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL)
    return m.group(1) if m else text


def parse_proposal(raw: str) -> SQLProposal:
    try:
        return SQLProposal.model_validate(json.loads(_strip_fences(raw)))
    except (ValueError, ValidationError) as exc:
        raise AIServiceError("The model returned a response in an unexpected format.") from exc


def format_schema(tables: dict[str, list[tuple[str, str]]]) -> str:
    lines, size = [], 0
    for name, cols in tables.items():
        line = f"{name}: " + ", ".join(f"{c} {t}" for c, t in cols)
        size += len(line)
        if size > MAX_SCHEMA_CHARS:
            lines.append("... (schema truncated)")
            break
        lines.append(line)
    return "\n".join(lines) or "(no application tables visible)"


def _strip_query_text(results: list[CheckResult]) -> list[dict]:
    """Remove SQL text from details before sending anything to the model."""
    out = []
    for r in results:
        d = r.model_dump(mode="json")
        d["details"] = [
            {k: v for k, v in row.items() if k != "query"} for row in d["details"][:10]
        ]
        out.append(d)
    return out


class AIOrchestrator:
    def __init__(self, settings: Settings, conn: psycopg.Connection | None, target: TargetInfo | None):
        self.settings = settings
        self.conn = conn
        self.target = target
        self.client = OllamaClient(settings.ollama)
        self.policy = SQLPolicy.from_config(settings.query)

    def close(self) -> None:
        self.client.close()

    def propose_sql(
        self, question: str, schemas: list[str] | None = None
    ) -> tuple[SQLProposal, ValidatedSQL, list[str]]:
        assert self.conn is not None and self.target is not None
        tables, truncated = inventory.columns_overview(self.conn, schemas)
        warnings = ["Schema metadata was truncated for the prompt."] if truncated else []
        msgs = prompts.sql_messages(
            question, self.target.database, self.target.server_version_num // 10000,
            format_schema(tables),
        )
        raw = self.client.chat(msgs, json_mode=True)
        proposal = parse_proposal(raw)
        if not proposal.sql.strip():
            raise AIServiceError(
                "The model could not produce SQL for this request: "
                f"{proposal.explanation or 'no explanation given'}"
            )
        validated = validate_sql(proposal.sql, self.policy)  # raises SQLValidationError (exit 4)
        log.info("ai sql proposed and validated")
        return proposal, validated, warnings

    def explain_health(self, results: list[CheckResult]) -> str:
        payload = json.dumps(_strip_query_text(results), default=str)
        text = self.client.chat(prompts.explain_messages(payload)).strip()
        if not text:
            raise AIServiceError("The model returned an empty explanation.")
        return text


__all__ = ["AIOrchestrator", "SQLProposal", "parse_proposal", "PgAgentError"]
