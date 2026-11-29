import csv
import io
import json

from pgagent.reporting.models import Report


def _flat(value):
    if isinstance(value, (dict, list)):
        return json.dumps(value, default=str)
    return "" if value is None else value


def render_csv(report: Report) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(report.columns)
    for row in report.rows:
        writer.writerow([_flat(row.get(c)) for c in report.columns])
    return buf.getvalue()
