"""Plays BioNodulo's backend in tests/start_and_leave.rs.

It takes the arguments the shell gives, answers what the shell asks, and starts
a tool that would run for ten minutes, in a session of its own as the real one
does. What happens to it is written to the files below the workspace. Only the
standard library: it runs on whatever Python the test computer has.
"""

import argparse
import json
import os
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PAGE = """<!doctype html><title>stand-in editor</title><body>The editor</body><script>
addEventListener('pagehide', () => fetch('/saved', { method: 'POST', keepalive: true }));
fetch('/play/report').then((answer) => answer.json()).then((wanted) => {
  if (wanted) window.__TAURI__.core.invoke('open_in_window', { url: '/report', title: 'stand-in report' });
});
</script>"""

parser = argparse.ArgumentParser()
parser.add_argument("--host")
parser.add_argument("--port", type=int)
parser.add_argument("--project-root", type=Path)
parser.add_argument("--stop-when-stdin-closes", action="store_true")
args = parser.parse_args()
root: Path = args.project_root
print(f"Root: {root}", flush=True)
sessions = {"start_new_session": True} if os.name != "nt" else {}
tool = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"], stdin=subprocess.DEVNULL, **sessions)


def note(name: str, text: str) -> None:
    with open(root / name, "a", encoding="utf-8") as file:
        file.write(text + "\n")


def stop(why: str) -> None:
    if (root / "stops-slowly").exists():
        time.sleep(4)
    note("stopped", why)
    tool.kill()
    os._exit(0)


def end_with_stdin() -> None:
    while os.read(0, 1024):
        pass
    stop("the end of standard input")


class Backend(BaseHTTPRequestHandler):
    def answer(self, body: str, kind: str = "application/json") -> None:
        data = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-BioNodulo-Launch", os.environ.get("BIONODULO_LAUNCH_ID", ""))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802 - the http.server interface
        if self.path == "/api/health":
            self.answer('{"status": "ok"}')
        elif self.path == "/api/queue":
            runs = root / "queue.json"
            self.answer(runs.read_text() if runs.exists() else '{"pending": [], "running": []}')
        elif self.path == "/play/report":
            self.answer(json.dumps((root / "opens-a-report").exists()))
        elif self.path == "/report":
            note("report", "shown")
            self.answer("<!doctype html><title>stand-in report</title>", "text/html")
        elif self.path == "/":
            note("editor", "shown")
            self.answer(PAGE, "text/html")
        else:
            self.send_error(404)

    def do_POST(self) -> None:  # noqa: N802
        note("saved", self.path)
        self.answer("{}")

    def log_message(self, *_: object) -> None:
        pass


signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=stop, args=("SIGTERM",)).start())
if args.stop_when_stdin_closes:
    threading.Thread(target=end_with_stdin, daemon=True).start()
server = ThreadingHTTPServer((args.host, args.port), Backend)
(root / "environment.json").write_text(json.dumps(dict(os.environ)), encoding="utf-8")
note("started", json.dumps({"backend": os.getpid(), "tool": tool.pid, "port": args.port}))
server.serve_forever()
