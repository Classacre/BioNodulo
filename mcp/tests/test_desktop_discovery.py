"""The desktop tools find the running desktop app through its discovery file."""
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from unittest.mock import AsyncMock, patch

import httpx

from bionodulo_mcp import config, server
from bionodulo_mcp.client import ApiError, DesktopClient
from bionodulo_mcp.config import DEVELOPMENT_DESKTOP_URL, DesktopLocator, env_flag


class _Backend(BaseHTTPRequestHandler):
    """A desktop backend that answers /api/health, a tiny node catalogue and stored runs."""

    catalogue: dict = {}
    runs: dict = {}

    def do_GET(self):  # noqa: N802 - the http.server interface
        path = self.path.partition("?")[0]
        if path == "/api/health":
            body = {"status": "ok"}
        elif path == "/api/object_info":
            body = self.catalogue
        elif path.startswith("/api/runs/") and path[len("/api/runs/"):] in self.runs:
            body = self.runs[path[len("/api/runs/"):]]
        else:
            self.send_error(404)
            return
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class _Running:
    def __enter__(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Backend)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


def _closed_port_url() -> str:
    with _Running() as backend:
        url = backend.url
    return url


class DiscoveryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.file = Path(self.folder.name) / "backend.json"
        self.env = patch.dict(os.environ, {"BIONODULO_DESKTOP_DISCOVERY_FILE": str(self.file)})
        self.env.start()
        os.environ.pop("BIONODULO_DESKTOP_URL", None)

    def tearDown(self):
        self.env.stop()
        self.folder.cleanup()

    def announce(self, url: str, schema: int = 1) -> None:
        self.file.write_text(json.dumps({
            "schema": schema, "url": url, "port": urlsplit(url).port or 0, "app_version": "0.1.1-alpha.10",
            "started_at": 1763630071,
        }), encoding="utf-8")

    async def test_a_running_app_is_found_through_its_file(self):
        with _Running() as backend:
            self.announce(backend.url)
            self.assertEqual(await DesktopLocator().url(), (backend.url, "discovery"))

    async def test_without_a_file_the_development_backend_is_used(self):
        self.assertEqual(await DesktopLocator().url(), (DEVELOPMENT_DESKTOP_URL, "development"))

    async def test_a_stale_file_whose_backend_is_gone_is_ignored(self):
        self.announce(_closed_port_url())
        self.assertEqual(await DesktopLocator().url(), (DEVELOPMENT_DESKTOP_URL, "development"))

    async def test_a_file_naming_another_computer_is_never_probed(self):
        probe = AsyncMock(return_value=True)
        with patch.object(config, "_answers_health", probe):
            for url in ("http://192.168.1.4:8188", "http://127.0.0.1.attacker.test:8188",
                        "https://127.0.0.1:8188", "http://user@127.0.0.1:8188", "http://127.0.0.1:8188/x"):
                self.announce(url)
                self.assertEqual(await DesktopLocator().url(), (DEVELOPMENT_DESKTOP_URL, "development"), url)
        probe.assert_not_awaited()

    async def test_another_schema_or_a_broken_file_is_ignored(self):
        with _Running() as backend:
            self.announce(backend.url, schema=2)
            self.assertEqual((await DesktopLocator().url())[1], "development")
            # Python reads JSON's true as 1.
            self.announce(backend.url, schema=True)
            self.assertEqual((await DesktopLocator().url())[1], "development")
            self.file.write_text("{not json", encoding="utf-8")
            self.assertEqual((await DesktopLocator().url())[1], "development")

    async def test_the_variable_wins_over_the_file(self):
        with _Running() as backend, patch.dict(os.environ, {"BIONODULO_DESKTOP_URL": "http://127.0.0.1:9999"}):
            self.announce(backend.url)
            self.assertEqual(await DesktopLocator().url(), ("http://127.0.0.1:9999", "environment"))

    async def test_an_accepted_file_is_probed_again_only_when_it_changes(self):
        locator = DesktopLocator()
        probe = AsyncMock(return_value=True)
        with patch.object(config, "_answers_health", probe):
            self.announce("http://127.0.0.1:8188")
            await locator.url()
            await locator.url()
            self.assertEqual(probe.await_count, 1)
            self.announce("http://127.0.0.1:8300")
            self.assertEqual(await locator.url(), ("http://127.0.0.1:8300", "discovery"))
            self.assertEqual(probe.await_count, 2)
        # A refused probe is not remembered: the next call asks again.
        refused = AsyncMock(return_value=False)
        with patch.object(config, "_answers_health", refused):
            self.announce("http://127.0.0.1:8301")
            await locator.url()
            await locator.url()
            self.assertEqual(refused.await_count, 2)

    async def test_the_tools_use_the_discovered_backend_and_page_the_catalogue(self):
        _Backend.catalogue = {
            f"node_{i}": {"display_name": f"Node {i}", "category": "test", "input": {"required": {}}} for i in range(120)
        }
        with _Running() as backend, patch.object(server, "_desktop", None), \
                patch.object(server, "_desktop_locator", DesktopLocator()):
            self.announce(backend.url)
            status = await server.desktop_status()
            self.assertEqual(status, {"ok": True, "url": backend.url, "found_by": "discovery", "status": "reachable"})
            page = await server.desktop_list_node_types(limit=50, offset=100)
            self.assertEqual((page["total"], page["offset"], page["limit"], len(page["nodes"])), (120, 100, 50, 20))
            self.assertEqual(page["nodes"][0], {"node_type": "node_100", "display_name": "Node 100", "category": "test"})
            found = await server.desktop_list_node_types(search="NODE 11", limit=5)
            self.assertEqual(found["total"], 11)
            self.assertEqual(len(found["nodes"]), 5)
            await server._desktop.aclose()

    async def test_a_run_answer_names_its_workflow_but_never_carries_its_parameters(self):
        secret = "sk-planted-4f9c2e7a1b"
        _Backend.runs = {"run_1": {
            "run_id": "run_1", "status": "completed", "workflow_id": "wf_1", "workflow_name": "Annotate",
            "node_statuses": [{"node_id": "n1", "status": "completed"}], "result": {"status": "completed"},
            "workflow": {"id": "wf_1", "nodes": [
                {"id": "n1", "type": "OpenAIChatNode", "params": {"api_key": secret, "model": "gpt"}},
                {"id": "n2", "type": "TextOutputNode", "params": {"auth": {"password": secret}}},
            ], "edges": [{"source": "n1", "target": "n2"}]},
        }}
        with _Running() as backend, patch.object(server, "_desktop", None), \
                patch.object(server, "_desktop_locator", DesktopLocator()):
            self.announce(backend.url)
            run = await server.desktop_get_run("run_1")
            await server._desktop.aclose()
        self.assertNotIn(secret, json.dumps(run))
        self.assertNotIn("workflow", run)
        self.assertEqual((run["workflow_id"], run["workflow_name"], run["node_count"]), ("wf_1", "Annotate", 2))
        self.assertEqual((run["status"], run["node_statuses"][0]["node_id"]), ("completed", "n1"))

    async def test_node_listing_bounds(self):
        with self.assertRaisesRegex(Exception, "limit must be"):
            await server.desktop_list_node_types(limit=201)
        with self.assertRaisesRegex(Exception, "offset must"):
            await server.desktop_list_node_types(offset=-1)


class DesktopClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_one_http_client_serves_every_call(self):
        real_client = httpx.AsyncClient
        made = []

        def client_factory(**kwargs):
            made.append(kwargs)
            return real_client(**kwargs, transport=httpx.MockTransport(lambda request: httpx.Response(200, json={})))

        with patch("bionodulo_mcp.client.httpx.AsyncClient", side_effect=client_factory):
            client = DesktopClient("http://127.0.0.1:8188")
            await client.get("/api/queue")
            await client.get("/api/history")
            await client.post("/api/workflow/validate", json={"workflow": {}})
            await client.aclose()
        self.assertEqual(len(made), 1)
        self.assertIs(made[0]["trust_env"], False)

    async def test_an_unreachable_backend_names_every_way_to_start_one(self):
        client = DesktopClient(_closed_port_url())
        with self.assertRaises(Exception) as caught:
            await client.get("/api/health")
        message = str(caught.exception)
        self.assertIn("Start BioNodulo Desktop", message)
        self.assertIn("python main.py --dev --port 8765", message)
        self.assertIn("BIONODULO_DESKTOP_URL", message)
        await client.aclose()

    async def test_a_call_whose_client_is_closed_on_its_way_reports_an_unreachable_app(self):
        client = DesktopClient("http://127.0.0.1:8188")
        http = client._http()
        await http.aclose()
        with self.assertRaisesRegex(ApiError, "Cannot reach the local BioNodulo app"):
            await client.get("/api/queue")

    async def test_the_status_looks_the_address_up_once(self):
        locator = AsyncMock()
        locator.url.side_effect = [("http://127.0.0.1:8188", "discovery"), ("http://127.0.0.1:8300", "development")]
        with patch.object(server, "_desktop", None), patch.object(server, "_desktop_locator", locator), \
                patch.object(DesktopClient, "ping", AsyncMock(return_value=True)):
            status = await server.desktop_status()
        self.assertEqual((status["url"], status["found_by"]), ("http://127.0.0.1:8188", "discovery"))
        self.assertEqual(locator.url.await_count, 1)

    async def test_a_moved_backend_gets_a_new_client(self):
        locator = AsyncMock()
        locator.url.side_effect = [("http://127.0.0.1:8188", "discovery"), ("http://127.0.0.1:8188", "discovery"),
                                   ("http://127.0.0.1:8300", "discovery")]
        with patch.object(server, "_desktop", None), patch.object(server, "_desktop_locator", locator):
            first = await server._desktop_client()
            self.assertIs(await server._desktop_client(), first)
            moved = await server._desktop_client()
            self.assertIsNot(moved, first)
            self.assertEqual(moved.base_url, "http://127.0.0.1:8300")


class EnvFlagTests(unittest.TestCase):
    def test_switches_ignore_case(self):
        for value, expected in (("0", False), ("FALSE", False), ("No", False), ("off", False), ("1", True),
                                ("TRUE", True), ("", True)):
            with self.subTest(value=value), patch.dict(os.environ, {"BIONODULO_TEST_FLAG": value}):
                self.assertIs(env_flag("BIONODULO_TEST_FLAG", True), expected)


if __name__ == "__main__":
    unittest.main()
