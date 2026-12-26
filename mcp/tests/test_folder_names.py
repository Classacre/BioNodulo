"""The server and its installer work for a person whose name is in any script.

Both run as a separate process here: which letters a pipe takes is decided
when the interpreter starts.
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from fastmcp import Client
from fastmcp.client.transports import StdioTransport

PERSONS = ("Łukasz", "Ωμέγα", "山田", "🧬", "Ada Lovelace", "Müller")


def _environment(home: Path) -> dict[str, str]:
    """A person's computer: their folders, and nothing that tells Python how to write."""
    kept = {
        key: value for key, value in os.environ.items()
        if not key.upper().startswith(("PYTHON", "BIONODULO_", "CLERK_"))
    }
    return {
        **kept, "PYTHONPATH": os.environ.get("PYTHONPATH", ""),
        "HOME": str(home), "USERPROFILE": str(home), "APPDATA": str(home / "AppData" / "Roaming"),
        "XDG_DATA_HOME": str(home / ".local" / "share"), "XDG_CONFIG_HOME": str(home / ".config"),
        "BIONODULO_CLOUD": "0",
    }


def _data_folder(home: Path) -> Path:
    if sys.platform == "win32":
        return home / "AppData" / "Roaming"
    if sys.platform == "darwin":
        return home / "Library" / "Application Support"
    return home / ".local" / "share"


class _Backend(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - the http.server interface
        data = json.dumps({"status": "ok"}).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class FolderNameTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def test_the_installer_registers_and_says_where(self):
        for person in PERSONS:
            with self.subTest(person=person):
                home = self.folder / person
                home.mkdir()
                done = subprocess.run(
                    [sys.executable, "-m", "bionodulo_mcp.server", "install", "--client", "codex"],
                    # What a pipe takes on a western Windows, on every system.
                    env={**_environment(home), "PYTHONIOENCODING": "cp1252"},
                    capture_output=True, timeout=120,
                )
                self.assertEqual(done.returncode, 0, done.stderr.decode("ascii", "replace"))
                self.assertIn(b"registered BioNodulo", done.stdout)
                self.assertIn(b"Complete OAuth sign-in", done.stdout)
                self.assertTrue((home / ".codex" / "config.toml").is_file())

    async def test_the_server_finds_the_desktop_app(self):
        backend = ThreadingHTTPServer(("127.0.0.1", 0), _Backend)
        self.addCleanup(backend.server_close)
        self.addCleanup(backend.shutdown)
        threading.Thread(target=backend.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{backend.server_address[1]}"
        home = self.folder.joinpath(*PERSONS)
        data = _data_folder(home) / "com.bionodulo.desktop"
        data.mkdir(parents=True)
        (data / "backend.json").write_text(json.dumps({"schema": 1, "url": url}), encoding="utf-8")

        server = StdioTransport(
            command=sys.executable, args=["-m", "bionodulo_mcp.server"], env=_environment(home),
        )
        async with Client(server) as client:
            answer = await client.call_tool("desktop_status")

        self.assertIn(url, json.dumps(answer.structured_content or [str(part) for part in answer.content]))


if __name__ == "__main__":
    unittest.main()
