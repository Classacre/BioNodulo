"""A cloud workflow's secrets never reach the MCP host, and a mask the host writes back keeps the stored value."""
import copy
import json
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from fastmcp.exceptions import ToolError

from bionodulo_mcp import server
from bionodulo_mcp._vendored.credentials import redact_value_text
from bionodulo_mcp._vendored.secret_keys import INLINE_SECRET_EXAMPLES, OMITTED_URL_MARKS

PLANTED = (
    "NAMED-0123456789", "NESTED-0123456789", "URLPASS-0123456789", "URLQUERY-0123456789", "BODYJSON-0123456789",
    "INLINE-CMD-SECRET-0123456789", "ENVTEXT-0123456789",
)
NAMED, NESTED, IN_URL, IN_QUERY, IN_BODY, IN_COMMAND, IN_EXPORT = PLANTED
URL = f"https://user:{IN_URL}@api.example.org/v1/x?api_key={IN_QUERY}&q=1"
A, B = {"host": "a.org", "password": "HOSTA-0123456789"}, {"host": "b.org", "password": "HOSTB-0123456789"}


def _definition(**params):
    return {
        "nodes": [
            {"id": "fetch", "type": "http_request", "position": [0, 0], "params": {
                "url": URL, "api_key": NAMED, "login": {"password": NESTED}, "password": "",
                "body": json.dumps({"password": IN_BODY, "user": "ada"}), **params,
            }},
            {"id": "shell", "type": "generic_command", "position": [300, 0], "params": {
                "command": f"curl -H 'Authorization: Bearer {IN_COMMAND}' https://x && export API_KEY={IN_EXPORT}",
            }},
        ],
        "edges": [],
    }


class WorkflowMaskingTests(unittest.IsolatedAsyncioTestCase):
    def serve(self, definition):
        self.stored = definition
        self.client = MagicMock()
        self.client.get = AsyncMock(side_effect=lambda path: {
            "id": "w", "name": "Secrets", "definition": copy.deepcopy(definition), "updatedAt": "2026-12-22T10:00:00.000Z"})
        self.client.put = AsyncMock(return_value={"id": "w"})
        self.client.post = AsyncMock(return_value={"id": "w2"})
        patcher = patch.object(server, "_cloud_client", return_value=self.client)
        patcher.start()
        self.addCleanup(patcher.stop)

    async def read(self):
        return copy.deepcopy((await server.get_workflow("w"))["definition"])

    async def test_get_workflow_shows_none_of_them(self):
        self.serve(_definition())
        answer = await server.get_workflow("w")
        for value in PLANTED:
            self.assertNotIn(value, json.dumps(answer))
        self.assertEqual((answer["name"], answer["updatedAt"]), ("Secrets", "2026-12-22T10:00:00.000Z"))
        params = answer["definition"]["nodes"][0]["params"]
        self.assertEqual(params["url"], "https://***@api.example.org/v1/x?***")
        self.assertEqual((params["api_key"], params["password"]), ("***", ""))

    async def test_a_definition_written_back_keeps_the_stored_values(self):
        self.serve(_definition(servers=[A, B]))
        definition = await self.read()
        definition["nodes"][0]["params"]["method"] = "PUT"
        definition["nodes"].reverse()
        await server.update_workflow("w", definition=definition)
        saved = self.client.put.await_args.kwargs["json"]["definition"]
        fetch, shell = self.stored["nodes"]
        self.assertEqual(saved["nodes"], [shell, {**fetch, "params": {**fetch["params"], "method": "PUT"}}])

    async def test_a_body_changed_elsewhere_keeps_its_masked_member(self):
        self.serve(_definition())
        definition = await self.read()
        definition["nodes"][0]["params"]["body"] = json.dumps({"password": "***", "user": "bob"})
        await server.update_workflow("w", definition=definition)
        saved = self.client.put.await_args.kwargs["json"]["definition"]["nodes"][0]["params"]
        self.assertEqual(json.loads(saved["body"]), {"password": IN_BODY, "user": "bob"})

    async def test_a_value_changed_around_a_mask_is_refused(self):
        for node, name, value in (
            (0, "url", "https://***@api.example.org/v2/x?***"),
            (0, "url", f"https://api.example.org/v1/x {OMITTED_URL_MARKS[0]}"),
            (0, "body", '{"passwd": "***", "user": "ada"}'),
            (0, "login", {"passwd": "***"}),
            (1, "command", "***"),
        ):
            with self.subTest(name=name, value=value):
                self.serve(_definition())
                definition = await self.read()
                definition["nodes"][node]["params"][name] = value
                with self.assertRaisesRegex(ToolError, f"Nothing was saved: '{name}' of node"):
                    await server.update_workflow("w", definition=definition)
                self.client.put.assert_not_awaited()

    async def test_no_entry_of_a_list_gets_another_one_s_credential(self):
        read_a, read_b = {**A, "password": "***"}, {**B, "password": "***"}
        cases = {
            "first entry removed": ([A, B], [read_b]),
            "entries reversed": ([A, B], [read_b, read_a]),
            "new entry in front": ([A, B], [{"host": "c.org"}, read_a, read_b]),
            "member renamed": ([A, B], [{"host": "a.org", "passwd": "***"}, read_b]),
            "two that read alike, one removed": ([A, {**A, "password": "HOSTB-0123456789"}], [read_a]),
        }
        for case, (stored, written) in cases.items():
            for shape in (list, json.dumps):
                with self.subTest(case=case, shape=shape.__name__):
                    self.serve(_definition(servers=shape(stored)))
                    definition = await self.read()
                    as_read = copy.deepcopy(definition)
                    definition["nodes"][0]["params"]["servers"] = shape(written)
                    with self.assertRaisesRegex(ToolError, "'servers' of node 'fetch'"):
                        await server.update_workflow("w", definition=definition)
                    self.client.put.assert_not_awaited()
                    await server.update_workflow("w", definition=as_read)
                    self.assertEqual(self.client.put.await_args.kwargs["json"]["definition"], self.stored)

    async def test_a_definition_without_a_mask_is_written_as_given(self):
        self.serve(_definition())
        definition = _definition(api_key="typed-by-host")
        await server.update_workflow("w", name="New", definition=definition)
        self.client.get.assert_not_awaited()
        self.client.put.assert_awaited_once_with("/api/workflows/w", json={"name": "New", "definition": definition, "audit": {"app": True}})

    async def test_a_copy_does_not_hold_the_text_of_a_mask_as_a_secret(self):
        self.serve(_definition())
        await server.create_workflow("Copy", definition=await self.read())
        params = self.client.post.await_args.kwargs["json"]["definition"]["nodes"][0]["params"]
        self.assertNotIn("api_key", params)
        self.assertEqual(params["login"], {})

    def test_the_shared_examples(self):
        for example in INLINE_SECRET_EXAMPLES:
            with self.subTest(text=example["text"]):
                shown = redact_value_text(example["text"])
                for secret in example["hidden"]:
                    self.assertNotIn(secret, shown)
                for part in example["kept"]:
                    self.assertIn(part, shown)


if __name__ == "__main__":
    unittest.main()
