"""The cloud tools read the website's pages the way the website hands them out."""
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
from fastmcp.exceptions import ToolError

from bionodulo_mcp import server
from bionodulo_mcp.client import ApiError, CloudClient

RUN = "00000000-0000-4000-8000-000000000004"


def _event_log(after_seq: int, limit: int, stored: list[dict], page_cap: int = 120) -> dict:
    events = [event for event in stored if event["seq"] > after_seq][:min(limit, page_cap)]
    last = events[-1]["seq"] if events else after_seq
    return {"events": events, "nextAfterSeq": last, "truncated": any(event["seq"] > last for event in stored)}


class RunEventTests(unittest.IsolatedAsyncioTestCase):
    stored = [
        *({"seq": i + 1, "type": "log", "payload": {"line": f"step {i}"}} for i in range(300)),
        {"seq": 301, "type": "node_error", "payload": {"node_id": "fastqc", "error": "exit 2"}},
        {"seq": 302, "type": "run_failed", "payload": {}},
    ]

    def client(self):
        client = MagicMock()
        client.get = AsyncMock(side_effect=lambda path, params: _event_log(params["after_seq"], params["limit"], self.stored))
        return client

    async def test_a_node_error_behind_300_log_events_is_found(self):
        client = self.client()
        with patch.object(server, "_cloud_client", return_value=client):
            first = await server.get_run_events(RUN)
            self.assertNotIn("node_error", [event["type"] for event in first["events"]])
            self.assertEqual((first["nextAfterSeq"], first["truncated"]), (100, True))

            found = await server.get_run_events(RUN, types=["node_error"])
            self.assertEqual(found, {"events": [self.stored[300]], "nextAfterSeq": 302, "truncated": False})

            one = await server.get_run_events(RUN, limit=1, types=["node_error", "run_failed"])
            self.assertEqual(one, {"events": [self.stored[300]], "nextAfterSeq": 301, "truncated": True})
        client.get.assert_any_await(f"/api/runs/{RUN}/events", params={"after_seq": 0, "limit": 500, "reader": "program"})

    async def test_a_search_reads_a_bounded_number_of_pages(self):
        client = MagicMock()
        client.get = AsyncMock(side_effect=lambda path, params: {
            "events": [{"seq": params["after_seq"] + 1, "type": "log"}], "nextAfterSeq": params["after_seq"] + 1,
            "truncated": True,
        })
        with patch.object(server, "_cloud_client", return_value=client):
            found = await server.get_run_events(RUN, types=["node_error"])
        self.assertEqual(found, {"events": [], "nextAfterSeq": server.RUN_EVENT_SEARCH_PAGES, "truncated": True})
        self.assertEqual(client.get.await_count, server.RUN_EVENT_SEARCH_PAGES)

    async def test_bounds_are_checked_before_any_request(self):
        with patch.object(server, "_cloud_client") as client:
            with self.assertRaises(ToolError):
                await server.get_run_events(RUN, limit=501)
            with self.assertRaises(ToolError):
                await server.get_run_events(RUN, after_seq=-1)
            client.assert_not_called()


class FileTests(unittest.IsolatedAsyncioTestCase):
    async def test_files_are_listed_without_links_across_short_pages(self):
        row = {"key": "uploads/t/a.txt", "name": "a.txt", "size": 1, "updatedAt": "2026-10-01T00:00:00.000Z",
               "source": "upload", "runId": None}
        client = MagicMock()
        client.get = AsyncMock(side_effect=[
            {"success": True, "data": [], "truncated": True, "nextCursor": "c1"},
            {"success": True, "data": [row], "truncated": False, "nextCursor": None},
        ])
        with patch.object(server, "_cloud_client", return_value=client):
            listed = await server.list_files()
        self.assertEqual(listed, {"items": [row], "truncated": False})
        self.assertEqual([call.kwargs["params"] for call in client.get.await_args_list], [
            {"presign": "0", "limit": 500}, {"presign": "0", "cursor": "c1", "limit": 500},
        ])
        self.assertTrue(all(call.kwargs["envelope"] for call in client.get.await_args_list))

    async def test_a_listing_that_never_ends_stops_and_says_so(self):
        client = MagicMock()
        client.get = AsyncMock(return_value={"success": True, "data": [], "truncated": True, "nextCursor": "again"})
        with patch.object(server, "_cloud_client", return_value=client):
            listed = await server.list_files()
        self.assertEqual(listed, {"items": [], "truncated": True})
        self.assertEqual(client.get.await_count, server.FILE_LIST_REQUESTS)

    async def test_the_envelope_keeps_the_cursor(self):
        real_client = httpx.AsyncClient
        answer = {"success": True, "data": [], "truncated": True, "nextCursor": "c1"}
        with patch("bionodulo_mcp.client.httpx.AsyncClient", side_effect=lambda **kw: real_client(
                **kw, transport=httpx.MockTransport(lambda request: httpx.Response(200, json=answer)))):
            client = CloudClient("https://example.test", None)
            self.assertEqual(await client.get("/api/files", envelope=True), answer)
            self.assertEqual(await client.get("/api/files"), [])

    async def test_a_download_link_is_the_route_s_redirect(self):
        real_client = httpx.AsyncClient
        requests = []

        def respond(request):
            requests.append(request)
            if request.url.params["key"] == "missing":
                return httpx.Response(404, json={"success": False, "error": "File not found"})
            return httpx.Response(302, headers={"location": "https://storage.example/a.txt?X-Amz-Signature=s"})

        with patch("bionodulo_mcp.client.httpx.AsyncClient", side_effect=lambda **kw: real_client(
                **kw, transport=httpx.MockTransport(respond))), \
                patch.object(server, "_cloud_client", return_value=CloudClient("https://example.test", None)):
            link = await server.get_download_url("uploads/t/a.txt", "upload")
            with self.assertRaisesRegex(ToolError, "File not found"):
                await server.get_download_url("missing", "output")
        self.assertEqual(link, {"key": "uploads/t/a.txt", "source": "upload",
                                "url": "https://storage.example/a.txt?X-Amz-Signature=s", "expires_in_seconds": 900})
        self.assertEqual(requests[0].url.path, "/api/files/download")
        self.assertEqual(dict(requests[0].url.params), {"key": "uploads/t/a.txt", "source": "upload"})

    async def test_a_redirect_of_the_api_itself_is_no_download_link(self):
        real_client = httpx.AsyncClient
        path = "/api/files/download"
        for status, location in (
            (308, "https://www.example.test/api/files/download?key=a"), (302, "https://www.example.test/api/files/download?key=a"),
            (302, "https://example.test/sign-in"), (302, "/sign-in"), (302, "https://app.other.test/api/files/download?key=a"),
            (307, "https://storage.example/a.txt"),
        ):
            with self.subTest(status=status, location=location), patch(
                    "bionodulo_mcp.client.httpx.AsyncClient", side_effect=lambda **kw: real_client(**kw, transport=httpx.MockTransport(
                        lambda request: httpx.Response(status, headers={"location": location})))):
                with self.assertRaisesRegex(ApiError, "returned no link"):
                    await CloudClient("https://example.test", None).redirect_target(path)

    async def test_a_redirect_without_a_link_is_an_error(self):
        real_client = httpx.AsyncClient
        with patch("bionodulo_mcp.client.httpx.AsyncClient", side_effect=lambda **kw: real_client(
                **kw, transport=httpx.MockTransport(lambda request: httpx.Response(200, json={})))):
            with self.assertRaises(ApiError):
                await CloudClient("https://example.test", None).redirect_target("/api/files/download")


class RunSizingTests(unittest.IsolatedAsyncioTestCase):
    async def test_runs_are_sized_by_compute_or_the_gpu_worker_with_no_default_name(self):
        with patch.object(server, "_cloud_client") as client:
            client.return_value.post = AsyncMock(return_value={"runId": "r"})
            client.return_value.get = AsyncMock(return_value=[])
            await server.submit_run("w")
            client.return_value.post.assert_awaited_with("/api/runs", json={"workflowId": "w", "audit": {"app": True}})
            await server.submit_run("w", vcpu=4, ram_gb=32)
            client.return_value.post.assert_awaited_with(
                "/api/runs", json={"workflowId": "w", "compute": {"vcpu": 4, "ramGb": 32}, "audit": {"app": True}})
            await server.estimate_run_cost(resource_profile="gpu", gpu_count=2)
            client.return_value.post.assert_awaited_with(
                "/api/billing/estimate", json={"resourceProfile": "gpu", "gpuCount": 2})
            for bad in ({"vcpu": 4}, {"resource_profile": "huge"}, {"gpu_count": 2}, {"resource_profile": "gpu", "gpu_count": 5}):
                with self.subTest(bad=bad), self.assertRaises(ToolError):
                    await server.submit_run("w", **bad)
            await server.list_runs()
            client.return_value.get.assert_awaited_with("/api/runs", params={"view": "summary"})

    async def test_an_answer_of_the_hosted_ai_is_waited_for_and_a_private_model_has_its_own_address(self):
        with patch.object(server, "_cloud_client") as client:
            client.return_value.post = AsyncMock(return_value={})
            for model, path in (("bionodulo-ai", "/api/ai/proxy/v1/chat/completions"),
                                ("bionodulo-private-claude-sonnet", "/api/ai/proxy/private/v1/chat/completions")):
                with self.subTest(model=model):
                    await server.chat_with_bionodulo_ai("Hi", model=model)
                    client.return_value.post.assert_awaited_with(
                        path, json={"model": model, "messages": [{"role": "user", "content": "Hi"}], "stream": False}, timeout=290)

    def test_the_submit_description_shows_sizes_and_the_input_shape(self):
        doc = server.submit_run.__doc__
        self.assertIn("extreme 128/1024", doc)
        self.assertIn('"uploadKey"', doc)
        # The key is the text the workflow holds, which the worker replaces; never an address of the input.
        self.assertIn("the exact text the step or", doc)
        self.assertNotRegex(doc, r"<node id>\.<")

    def test_the_descriptions_say_from_when_to_when_a_run_is_charged(self):
        estimate = " ".join(server.estimate_run_cost.__doc__.split())
        # The words of the website's price list (CHARGE_RULE_SHORT in its lib/pricing.ts).
        self.assertIn(
            "You pay by the second from the moment your machine has started until it is switched off, "
            "also when you cancel. Looking for a machine is free.", estimate)
        self.assertIn("also when it is cancelled", " ".join(server.submit_run.__doc__.split()))
        self.assertIn("before there is a machine it costs nothing", " ".join(server.cancel_run.__doc__.split()))


if __name__ == "__main__":
    unittest.main()
