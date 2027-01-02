"""Fixed, aggregate Prometheus gauges for the T3 v0.1.17 orchestration projections."""

import sqlite3
from contextlib import closing
from http.server import BaseHTTPRequestHandler, HTTPServer

DATABASE = "file:/data/.t3/userdata/statev2.sqlite?mode=ro"

# Use one snapshot. Never select payloads, identifiers, provider names or paths.
QUERY = """
SELECT
  count(*) FILTER (WHERE status IN ('preparing','starting','running')),
  count(*) FILTER (WHERE status = 'queued'),
  count(*) FILTER (WHERE status = 'waiting'),
  coalesce(max(unixepoch(completed_at)) FILTER (WHERE status = 'completed'), 0),
  (SELECT count(*) FROM orchestration_v2_projection_runtime_requests
   WHERE status = 'pending' AND kind IN
     ('command','file-read','file-change','permission','mcp-elicitation','user_input','auth_refresh'))
FROM orchestration_v2_projection_runs
"""
GAUGES = ("active_runs", "queued_runs", "waiting_runs", "last_completion_seconds", "pending_requests")


def metrics(database=DATABASE):
    with closing(sqlite3.connect(database, uri=True, timeout=1)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        values = db.execute(QUERY).fetchone()
    return "".join(f"# TYPE t3code_{key} gauge\nt3code_{key} {int(value)}\n"
                   for key, value in zip(GAUGES, values, strict=True)).encode()


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/metrics":
            self.send_error(404)
            return
        try:
            body = metrics()
        except sqlite3.Error:
            # A missing WAL, migration or incompatible schema must not look idle.
            self.send_error(503, "T3 activity unavailable")
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    HTTPServer(("", 9187), Handler).serve_forever()
