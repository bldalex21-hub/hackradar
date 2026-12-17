"""Minimal local web UI for Rules Radar.

Run: python -m rules_radar.web --port 8765
Serves on 127.0.0.1 only, with no external JS or CSS.
"""

import argparse
import html
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote

from .cli import build_report

PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Rules Radar</title>
<style>
body { font-family: system-ui, sans-serif; max-width: 60rem; margin: 2rem auto; padding: 0 1rem; color: #111; }
form { margin: 1rem 0; }
input[type=text] { width: 100%; padding: 0.4rem; }
pre { background: #f4f4f4; border: 1px solid #ddd; padding: 1rem; overflow-x: auto; white-space: pre-wrap; }
.error { color: #a00; }
</style>
</head>
<body>
<h1>Rules Radar</h1>
<p>Paste a hackathon URL to get a dated checklist (deadlines, deliverables,
disqualifiers) and warnings about hidden text aimed at AI agents.</p>
<form method="post" action="/">
  <p><label>Hackathon URL<br>
    <input type="text" name="url" placeholder="https://example.com/hackathon" required></label></p>
  <p><label>Timezone (IANA name)<br>
    <input type="text" name="tz" value="Europe/Bucharest"></label></p>
  <p><label><input type="checkbox" name="no_llm" value="1">
    Skip AI extraction (fetch + hidden scan only)</label></p>
  <p><button type="submit">Run</button></p>
</form>
<!-- RESULTS -->
</body>
</html>
"""

# In-memory store of rendered JSON reports for the download links.
RESULTS = {}


class RulesRadarHandler(BaseHTTPRequestHandler):
    server_version = "RulesRadar/1.0"

    def _send(self, status, body, content_type):
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path in ("/", ""):
            self._send(200, PAGE, "text/html; charset=utf-8")
            return
        if self.path.startswith("/download/"):
            key = unquote(self.path[len("/download/"):])
            payload = RESULTS.get(key)
            if payload is None:
                self._send(404, "not found", "text/plain; charset=utf-8")
                return
            data = payload.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header(
                "Content-Disposition", 'attachment; filename="rules-radar.json"'
            )
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        self._send(404, "not found", "text/plain; charset=utf-8")

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        form = parse_qs(self.rfile.read(length).decode("utf-8", "replace"))
        url = (form.get("url") or [""])[0].strip()
        tz = (form.get("tz") or ["Europe/Bucharest"])[0].strip() or "Europe/Bucharest"
        no_llm = (form.get("no_llm") or [""])[0] == "1"

        if not url:
            content = '<p class="error">Please enter a hackathon URL.</p>'
        else:
            try:
                report = build_report(url, tz=tz, no_llm=no_llm, max_pages=6)
            except Exception as exc:
                content = f'<p class="error">Error: {html.escape(str(exc))}</p>'
            else:
                key = uuid.uuid4().hex
                RESULTS[key] = report["json"]
                content = (
                    f"<p>{html.escape(report['summary'])}</p>"
                    f'<p><a href="/download/{key}">Download JSON</a></p>'
                    f"<pre>{html.escape(report['markdown'])}</pre>"
                )
        body = PAGE.replace("<!-- RESULTS -->", content)
        self._send(200, body, "text/html; charset=utf-8")

    def log_message(self, fmt, *args):
        pass  # keep the console quiet


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="rules_radar.web", description="Rules Radar local web UI"
    )
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), RulesRadarHandler)
    print(f"Rules Radar web UI on http://127.0.0.1:{args.port} (Ctrl-C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
