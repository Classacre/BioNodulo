"""A *** a host writes where it stands for no stored credential is refused or named, through the tools a host calls.

The website's MCP server answers the same (apps/web/__tests__/mcp-masks-without-a-value.test.ts there).
"""
import copy
import json
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from fastmcp.exceptions import ToolError

from bionodulo_mcp import server
from bionodulo_mcp._vendored.secret_keys import OMITTED_URL_MARKS

URL, URL_READ = "https://user:URLPASS-0123456789@h.org/x", "https://***@h.org/x"
PARAMS = {"url": URL, "api_key": "NAMED-0123456789", "servers": [{"host": "a", "password": "LISTED-0123456789"}]}
STORED = {
    "nodes": [{"id": "fetch", "type": "http_request", "position": [0, 0], "params": PARAMS},
              {"id": "shell", "type": "generic_command", "position": [300, 0], "params": {"command": "echo"}}],
    "edges": [],
}


class MasksWithoutAValueTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.cloud, self.desktop = MagicMock(), MagicMock()
        self.cloud.get = AsyncMock(side_effect=lambda path: {"id": "w", "definition": copy.deepcopy(STORED)})
        self.cloud.put = AsyncMock(return_value={"id": "w"})
        self.cloud.post = AsyncMock(return_value={"id": "w2"})
        self.desktop.post = AsyncMock(return_value={"valid": True})
        for patcher in (patch.object(server, "_cloud_client", return_value=self.cloud),
                        patch.object(server, "_desktop_client", AsyncMock(return_value=self.desktop))):
            patcher.start()
            self.addCleanup(patcher.stop)

    async def read(self):
        return copy.deepcopy((await server.get_workflow("w"))["definition"])

    async def test_a_copied_node_is_saved_and_named(self):
        definition = await self.read()
        definition["nodes"].append({**copy.deepcopy(definition["nodes"][0]), "id": "copy"})
        answer = await server.update_workflow("w", definition=definition)
        self.assertEqual(list(answer), ["warning", "id"])
        self.assertIn("Saved, but 'url' of node 'copy', 'api_key' of node 'copy', 'servers' of node 'copy' has no value",
                      answer["warning"])
        saved = self.cloud.put.await_args.kwargs["json"]["definition"]
        self.assertEqual(saved["nodes"][:2], STORED["nodes"])
        self.assertEqual(saved["nodes"][2]["params"], {"url": URL_READ, "servers": [{"host": "a"}]})

    async def test_the_audit_log_is_told_what_an_ai_did(self):
        await server.update_workflow("w", name="Renamed")
        self.assertEqual(self.cloud.put.await_args.kwargs["json"], {"name": "Renamed", "audit": {"app": True}})
        await server.create_workflow("New")
        self.assertEqual(self.cloud.post.await_args.kwargs["json"], {"name": "New", "audit": {"app": True}})
        # A run spends credits: started or cancelled by an AI, it is not the person's own.
        await server.submit_run("w")
        self.assertEqual(self.cloud.post.await_args.kwargs["json"], {"workflowId": "w", "audit": {"app": True}})
        await server.cancel_run("run-1")
        self.assertEqual(self.cloud.post.await_args.args, ("/api/runs/run-1/cancel",))
        self.assertEqual(self.cloud.post.await_args.kwargs["json"], {"audit": {"app": True}})

    async def test_a_changed_id_and_a_moved_value_are_refused(self):
        renamed, moved = await self.read(), await self.read()
        renamed["nodes"][0]["id"] = "download"
        moved["nodes"][0]["params"]["link"] = moved["nodes"][0]["params"].pop("url")
        for definition, places in (
            (renamed, "'url' of node 'download', 'api_key' of node 'download', 'servers' of node 'download'"),
            (moved, "'link' of node 'fetch'"),
        ):
            with self.assertRaisesRegex(ToolError, f"Nothing was saved: {places} would lose a credential"):
                await server.update_workflow("w", definition=definition)
        self.cloud.put.assert_not_awaited()

    async def test_a_definition_written_back_as_read_carries_no_warning(self):
        self.assertEqual(await server.update_workflow("w", definition=await self.read()), {"id": "w"})

    async def test_a_workflow_created_from_one_that_was_read_names_what_it_lacks(self):
        answer = await server.create_workflow("Copy", definition=await self.read())
        self.assertIn("'url' of node 'fetch', 'api_key' of node 'fetch', 'servers' of node 'fetch' has no value",
                      answer["warning"])
        params = self.cloud.post.await_args.kwargs["json"]["definition"]["nodes"][0]["params"]
        self.assertEqual(params, {"url": URL_READ, "servers": [{"host": "a"}]})
        self.assertEqual(await server.create_workflow("Plain", definition={"nodes": [], "edges": []}), {"id": "w2"})

    async def test_an_address_with_a_mark_of_the_editor_s_context_is_created_as_written_and_named(self):
        url = f"https://h.org/x {OMITTED_URL_MARKS[0]}"
        definition = {"nodes": [{"id": "a", "type": "http_request", "params": {"url": url}}], "edges": []}
        answer = await server.create_workflow("Copy", definition=definition)
        self.assertEqual(self.cloud.post.await_args.kwargs["json"]["definition"], definition)
        self.assertIn("'url' of node 'a'", answer["warning"])

    async def test_the_desktop_app_checks_a_copy_with_words_for_its_masks_and_runs_what_was_given(self):
        read = await self.read()
        self.assertIn("***", json.dumps(read))
        await server.desktop_validate_workflow(read)
        await server.desktop_submit_run(read, dry_run=True)
        for call in self.desktop.post.await_args_list:
            sent = call.kwargs["json"]["workflow"]
            self.assertNotIn("***", json.dumps(sent))
            self.assertEqual(sent["nodes"][0]["params"]["url"], "https://masked@h.org/x")
        await server.desktop_submit_run(read)
        self.assertEqual(self.desktop.post.await_args.kwargs["json"]["workflow"], read)


if __name__ == "__main__":
    unittest.main()
