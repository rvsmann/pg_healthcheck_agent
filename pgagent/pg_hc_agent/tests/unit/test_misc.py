import json

from pgagent.ai.orchestrator import parse_proposal
from pgagent.database.inventory import parse_version
from pgagent.exceptions import AIServiceError
from pgagent.health.models import Status
from pgagent.health.thresholds import evaluate
from pgagent.reporting.csv_report import render_csv
from pgagent.reporting.json_report import render_json
from pgagent.reporting.models import Report
import pytest


def test_version_parsing():
    v = parse_version(170002, "17.2")
    assert (v.major, v.minor) == (17, 2)
    v = parse_version(100005, "10.5")
    assert (v.major, v.minor) == (10, 5)
    v = parse_version(90624, "9.6.24")
    assert v.major_label == "9.6" and v.minor == 24


def test_thresholds():
    assert evaluate(50, 80, 90) == Status.PASS
    assert evaluate(80, 80, 90) == Status.WARNING
    assert evaluate(95, 80, 90) == Status.CRITICAL
    assert evaluate(None, 80, 90) == Status.UNKNOWN


def test_parse_proposal():
    p = parse_proposal('```json\n{"sql": "SELECT 1", "explanation": "x"}\n```')
    assert p.sql == "SELECT 1"
    with pytest.raises(AIServiceError):
        parse_proposal("not json")


def test_reports():
    r = Report("op", "p", {"database": "d", "server_version": "17.2"}, ["a", "b"],
               [{"a": 1, "b": {"x": 1}}], summary={"n": 1})
    data = json.loads(render_json(r))
    assert data["target_profile"] == "p" and data["results"][0]["a"] == 1
    assert render_csv(r).splitlines()[0] == "a,b"
