"""What an MCP host reads of a run: its state, its log and its events without the credentials in them.

The website's MCP server answers the same (apps/web/__tests__/mcp-run-masking.test.ts there).
"""
import copy
import json
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from fastmcp.exceptions import ToolError

from bionodulo_mcp import server
from bionodulo_mcp.masking import LOG_LINE_MAX_CHARS

KEY = ["-----BEGIN RSA PRIVATE KEY-----", "MIIfakefakefakeRSAbody111", "-----END RSA PRIVATE KEY-----"]
LOG = [
    "starting", "  user: ada", "  pass: Yq7fakePass1", "api_key:", "  Kq7fakeKey22", "password: |", "  Bq7fakeBlock3", *KEY,
    "done", "+ mysql -h db -u ada -pZq9fakeWx7 reads",
]
SHOWN = [
    "starting", "  user: ada", "  pass: ***", "api_key:", "  ***", "password: |", "  ***", "***", "***", "***",
    "done", "+ mysql -h db -u ada -p*** reads",
]
PLANTED = ["Yq7fakePass1", "Kq7fakeKey22", "Bq7fakeBlock3", "MIIfake", "Zq9fakeWx7", "Rq7fakeRun", "Eq7fakeErr"]
TIME = "2026-12-24T03:34:18.538351+00:00"


class RunMaskingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.answer = {}
        self.client = MagicMock()
        self.client.get = AsyncMock(side_effect=lambda path, params=None: copy.deepcopy(self.answer))
        self.client.post = AsyncMock(return_value={"run_id": "r2", "status": "queued"})
        for patcher in (patch.object(server, "_cloud_client", return_value=self.client),
                        patch.object(server, "_desktop_client", AsyncMock(return_value=self.client))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def assert_hidden(self, answer):
        text = json.dumps(answer)
        self.assertEqual([value for value in PLANTED if value in text], [])

    async def test_a_local_run_hides_its_parameters_and_keeps_its_paths(self):
        path = "C:\\ws\\runs\\w_20261224_033418_a9392a\\c\\plot.png"
        cache_key = "4db0d9e7ed0a503d972df385d04e255a89848ca70ee16c431dc749749c6c0011"
        self.answer = {
            "run_id": "w_20261224_033418_a9392a", "status": "failed", "workflow_id": "wf-1", "client_session_id": "s-1",
            "workflow": {"nodes": [{"id": "c", "params": {"password": "Rq7fakeRun"}}]}, "run_dir": path,
            "node_statuses": [{"node_id": "c", "status": "failed", "error": "curl -u ada:Eq7fakeErr https://h.example"}],
            "result": {"status": "failed", "error": "login failed: password=Eq7fakeErr", "metadata": {
                "workflow_parameters": {"db_password": "Rq7fakeRun", "sample": "S1", "threads": 4},
                "nodes": {"c": {"cache_key": cache_key, "attempts": 1}}, "failed_nodes": ["c"],
            }, "artifacts": [{"node_id": "c", "port": "output", "path": path, "size": 12}]},
        }

        run = await server.desktop_get_run("r1")

        self.assert_hidden(run)
        self.assertNotIn("workflow", run)
        self.assertEqual(run["node_count"], 1)
        self.assertEqual(run["result"]["metadata"]["workflow_parameters"], {"db_password": "***", "sample": "S1", "threads": 4})
        self.assertEqual(run["result"]["error"], "login failed: password=***")
        self.assertEqual(run["result"]["metadata"]["nodes"], self.answer["result"]["metadata"]["nodes"])
        self.assertEqual(run["result"]["artifacts"], self.answer["result"]["artifacts"])
        for name in ("run_id", "status", "workflow_id", "client_session_id", "run_dir"):
            self.assertEqual(run[name], self.answer[name])

    async def test_a_page_of_the_local_log_is_masked_stream_by_stream(self):
        def entry(message, node_id="c", stream="stdout"):
            return {"node_id": node_id, "level": "info", "message": message, "timestamp": TIME, "stream": stream}

        others = [entry("  kept_out", stream="stderr"), entry("  kept_next", node_id="d")]
        # The two streams of a step may be mixed on a page, and the last line of one names the first of the next.
        entries = [entry(LOG[0]), others[0], *map(entry, LOG[1:]), entry("secret:"), others[1]]
        self.answer = {"run_id": "r1", "logs": entries, "total": 40, "offset": 10, "limit": 16, "has_more": True}

        page = await server.desktop_get_run_logs("r1", offset=10, limit=16)

        self.assert_hidden(page)
        mine = [item["message"] for item in page["logs"] if item["node_id"] == "c" and item["stream"] == "stdout"]
        self.assertEqual(mine, [*SHOWN, "secret:"])
        self.assertEqual([page["logs"][1], page["logs"][-1]], others)
        without = [{**item, "message": ""} for item in entries]
        self.assertEqual([{**item, "message": ""} for item in page["logs"]], without)
        self.assertEqual({**page, "logs": None}, {**self.answer, "logs": None})
        self.client.get.assert_awaited_once_with(
            "/api/runs/r1/logs", params={"offset": 10, "limit": 16, "reader": "program"})

    async def read_local_log(self, *messages):
        logs = [{"node_id": "c", "stream": "stdout", "level": "info", "message": text, "timestamp": TIME} for text in messages]
        self.answer = {"run_id": "r1", "logs": logs, "total": len(logs), "offset": 0, "limit": 200, "has_more": False}
        return [entry["message"] for entry in (await server.desktop_get_run_logs("r1"))["logs"]]

    async def test_a_very_long_line_of_the_local_log_is_cut_and_says_so(self):
        read = self.read_local_log
        row = '{"name": "API_KEY", "value": "Kq7fakeKey22", "n": 1}, '
        long = f"rows [{row * 8000}]"
        first, cut, last = await read("start", long, "done")

        self.assertEqual((first, last), ("start", "done"))
        self.assertTrue(cut.startswith('rows [{"name": "API_KEY", "value": "***", "n": 1}, '))
        # The characters are those of the masked line, in which each of the 8,000 values is three long.
        masked = len(long) - 8000 * (len("Kq7fakeKey22") - len("***"))
        self.assertTrue(cut.endswith(f" [... {masked - LOG_LINE_MAX_CHARS} more characters]"))
        self.assertNotIn("Kq7fake", cut)
        self.assertEqual(cut.index(" [... "), LOG_LINE_MAX_CHARS)

        # Wherever the line ends, no first part of a credential is left whose end would have given it away.
        filled = "reads=12 " * (LOG_LINE_MAX_CHARS // 9 + 1000)
        for beginning, end in (("https://ada:Kq7fakeKey22", "@host/x"), ("sk-live-Kq7fake", "Kq7fakeKey22")):
            [shown] = await read(f"{filled[: LOG_LINE_MAX_CHARS - len(beginning) - 1]} {beginning}{end}{' reads=12' * 1000}")
            self.assertNotIn("Kq7fake", shown, beginning)
            self.assertTrue(shown.endswith(" more characters]"))
        # A line that is short once it is masked needs no cut, and an ordinary one stays as it is.
        self.assertEqual(await read("password=" + "Kq7fakeKey22" * 9000), ["password=***"])
        ordinary = "reads=12 " * (LOG_LINE_MAX_CHARS // 9)
        self.assertEqual(await read(ordinary), [ordinary])

    async def test_the_end_of_a_very_long_line_still_hides_what_the_next_lines_hold(self):
        long = "ACGT" * 20_000
        pair = ('"name": "API_KEY",', '"value": "Kq7fakeKey22"')
        for name, lines in {
            "an object over several lines": ("start", "{", f'"seq": "{long}",', *pair, "}"),
            "a pair whose name ends the long line": ("start", "{", f'"seq": "{long}", {pair[0]}', pair[1], "}"),
            "an object in a list": ("start", '{"env": [', "{", f'"seq": "{long}",', *pair, "}", "]}"),
            "a group of credentials": ("start", "{", '"credentials": {', f'"seq": "{long}",', '"blob": "Kq7fakeKey22"', "}}"),
            "a page that begins with such a group": ('"credentials": {', f'"seq": "{long}",', '"blob": "Kq7fakeKey22"', "}"),
            "a page that is one object, whose group begins on the long line": (
                f'{{"credentials": {{"seq":"{long}",', '"user2":"Kq7fakeKey22"}}'),
            "a private key whose end is on the next page": (
                "start", f"{long} -----BEGIN RSA PRIVATE KEY-----", "MIIEKq7fakeKey22", "Kq7fakeKey22=="),
        }.items():
            with self.subTest(name):
                shown = await self.read_local_log(*lines)
                self.assertEqual(len(shown), len(lines))
                self.assertNotIn("Kq7fake", "\n".join(shown))

    async def test_the_status_of_a_cloud_run_hides_what_its_log_text_holds(self):
        starts = [f"[{TIME}] {'ERROR' if number % 2 else 'INFO'}: " for number in range(len(LOG))]
        # A message of several lines has the time in front of its first line only.
        starts[4] = starts[8] = ""
        text = "\n".join(start + line for start, line in zip(starts, LOG))
        self.answer = {
            "id": "r1", "status": "failed", "logs": f"[earlier log lines truncated]\n{text}", "logsLength": len(text),
            "errorMessage": "exit 1: --token Eq7fakeErr", "outputLocation": "s3://bucket/outputs/team/r1", "creditsUsed": 3,
            "workflowId": "w1", "createdAt": TIME,
        }

        run = await server.get_run_status("r1")

        self.assert_hidden(run)
        first, *lines = run["logs"].split("\n")
        self.assertEqual(first, "[earlier log lines truncated]")
        self.assertEqual(lines, [start + line for start, line in zip(starts, SHOWN)])
        self.assertEqual(run["errorMessage"], "exit 1: --token ***")
        unchanged = {name: value for name, value in self.answer.items() if name not in ("logs", "errorMessage")}
        self.assertEqual({name: run[name] for name in unchanged}, unchanged)

    def events(self):
        def line(message, node_id="c", level="INFO"):
            return {"ts": TIME, "level": level, "message": message, "node_id": node_id}

        return {"events": [
            {"seq": 1, "type": "log", "payload": {"lines": [line(text) for text in LOG[:4]]}, "createdAt": TIME},
            {"seq": 2, "type": "node_retry", "payload": {"node_id": "d", "attempts": 1}, "createdAt": TIME},
            {"seq": 3, "type": "node_error", "payload": {"node_id": "c", "error": "password: Eq7fakeErr"}, "createdAt": TIME},
            # The value of the name the first event ends with, behind a line of another step.
            {"seq": 4, "type": "log", "payload": {"lines": [
                line("  kept", node_id="d"), line("  kept", level="ERROR"), *(line(text) for text in LOG[4:]),
            ]}, "createdAt": TIME},
        ], "nextAfterSeq": 4, "truncated": True}

    async def test_the_events_of_a_run_are_masked_across_the_events_of_a_page(self):
        self.answer = self.events()

        page = await server.get_run_events("r1")

        self.assert_hidden(page)
        first, retry, error, last = page["events"]
        self.assertEqual([item["message"] for item in first["payload"]["lines"]], SHOWN[:4])
        self.assertEqual([item["message"] for item in last["payload"]["lines"]], ["  kept", "  kept", *SHOWN[4:]])
        self.assertEqual(retry, self.answer["events"][1])
        self.assertEqual(error["payload"], {"node_id": "c", "error": "password: ***"})
        self.assertEqual([event["seq"] for event in page["events"]], [1, 2, 3, 4])
        self.assertEqual((page["nextAfterSeq"], page["truncated"]), (4, True))

    async def test_the_events_of_given_types_are_masked_too(self):
        self.answer = {**self.events(), "truncated": False}
        found = await server.get_run_events("r1", types=["node_error", "log"])
        self.assert_hidden(found)
        self.assertEqual([event["seq"] for event in found["events"]], [1, 3, 4])
        self.assertEqual((found["nextAfterSeq"], found["truncated"]), (4, False))

        one = await server.get_run_events("r1", limit=1, types=["node_error"])
        self.assert_hidden(one)
        self.assertEqual((one["nextAfterSeq"], one["truncated"]), (3, True))

        self.answer["truncated"] = True
        searched = await server.get_run_events("r1", types=["node_error"])
        self.assert_hidden(searched)
        self.assertEqual((len(searched["events"]), searched["truncated"]), (server.RUN_EVENT_SEARCH_PAGES, True))

    async def test_an_answer_of_another_form_comes_back(self):
        for answer in ([], None, {"logs": None, "events": "x"}, {"logs": [1, {"message": 2}], "events": [
            None, {"type": "log"}, {"type": "log", "payload": {"lines": 3}}, {"type": "log", "payload": {"lines": ["a", None]}},
        ]}):
            self.answer = answer
            self.assertEqual(await server.get_run_status("r1"), answer)

    async def test_the_app_and_the_website_are_told_that_a_program_reads(self):
        self.answer = {"events": [], "truncated": False}
        await server.get_run_status("r1")
        await server.get_run_events("r1")
        await server.get_run_events("r1", types=["node_error"])
        for tool in (server.desktop_get_run, server.desktop_get_run_logs):
            await tool("r1")
        for tool in (server.desktop_get_queue, server.desktop_get_history):
            await tool()

        paths = [call.args[0] for call in self.client.get.await_args_list]
        self.assertEqual(paths, [
            "/api/runs/r1", "/api/runs/r1/events", "/api/runs/r1/events", "/api/runs/r1", "/api/runs/r1/logs", "/api/queue",
            "/api/history"])
        for call in self.client.get.await_args_list:
            self.assertEqual(call.kwargs["params"]["reader"], "program", call.args[0])

    async def test_the_reasons_in_the_queue_and_the_history_are_masked(self):
        failed = {"run_id": "r1", "status": "failed", "node_statuses": [
            {"node_id": "c", "status": "failed", "error": "refused: password=Eq7fakeErr"}]}
        for tool, name in ((server.desktop_get_queue, "running"), (server.desktop_get_history, "history")):
            self.answer = {name: [failed]}
            answer = await tool()
            self.assert_hidden(answer)
            self.assertEqual(answer[name][0]["node_statuses"][0]["error"], "refused: password=***")

    async def test_a_run_from_an_app_that_leaves_out_its_workflow_keeps_its_node_count(self):
        self.answer = {"run_id": "r1", "status": "completed", "node_count": 3}
        self.assertEqual(await server.desktop_get_run("r1"), self.answer)

    async def test_download_links_stay_whole(self):
        link = "https://bucket.example/r1/plot.png?X-Amz-Signature=0123456789abcdef&X-Amz-Expires=900"
        self.answer = {"outputs": [{"key": "outputs/team/r1/plot.png", "url": link}]}
        self.assertEqual(await server.get_run_outputs("r1"), self.answer)

    async def test_the_runs_resource_asks_for_the_summary(self):
        self.answer = [{"id": "r1", "status": "completed"}]
        self.assertEqual(json.loads(await server.runs_resource()), self.answer)
        # A summary row holds no log and no inputs; without this the website answers whole rows.
        self.client.get.assert_awaited_once_with("/api/runs", params={"view": "summary"})

    async def test_a_masked_run_parameter_is_not_sent_back(self):
        for parameters in ({"db_password": "***", "sample": "S1"}, {"source": "https://***@db.example/reads"}):
            name = next(iter(parameters))
            with self.assertRaisesRegex(ToolError, f"Nothing was started: the run parameter '{name}' holds .*Ask the person"):
                await server.desktop_submit_run({"nodes": []}, parameters=parameters)
        self.client.post.assert_not_awaited()

        await server.desktop_submit_run({"nodes": []}, dry_run=True, parameters={"db_password": "***"})
        stars = {"title": "***", "note": "*** read me ***", "db_password": "a***b"}
        await server.desktop_submit_run({"nodes": []}, parameters=stars)
        self.assertEqual(self.client.post.await_count, 2)
        self.assertEqual(self.client.post.await_args.kwargs["json"]["parameters"], stars)


if __name__ == "__main__":
    unittest.main()
