import copy
import io
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zipfile import ZipFile

from taskwright import core, models
from taskwright.studio import Studio

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.case = core.load(EXAMPLES / "invoice-exception.json")
        self.cut = core.find_cut(self.case, "payment-release")

    def test_release_separates_inputs_and_grader(self):
        with self.assertRaisesRegex(core.TaskError, "Approve"):
            core.export_task(self.case, self.cut, io.BytesIO())
        core.review(self.case, self.cut, "approved", "sample-reviewer")
        bundle = io.BytesIO()
        core.export_task(self.case, self.cut, bundle)
        match = io.BytesIO()
        core.export_task(self.case, self.cut, match)
        self.assertEqual(bundle.getvalue(), match.getvalue())
        with ZipFile(bundle) as archive:
            manifest = json.loads(archive.read("task.json"))
            data = "\n".join(archive.read(name).decode() for name in archive.namelist())
            self.assertEqual(manifest["input_sha256"], core.grader(self.case, self.cut)["input_sha256"])
            self.assertNotIn(self.cut["reference"], data)
            self.assertNotIn(self.cut["rubric"][0]["pass"], data)
            self.assertNotIn("workspace/second-receipt.csv", archive.namelist())

    def test_after_cutoff_evidence_is_blocked(self):
        self.cut["records"].append("late-receipt")
        with self.assertRaisesRegex(core.TaskError, "after the cutoff"):
            core.review(self.case, self.cut, "approved", "sample-reviewer")

    def test_rubric_changes_keep_attempt_but_expire_approval(self):
        core.review(self.case, self.cut, "approved", "sample-reviewer")
        endpoint = FakeEndpoint()
        attempt = models.attempt(endpoint, self.case, self.cut, "sample-a", "a")
        self.assertEqual(set(endpoint.calls[0][1]), {"prompt", "files"})
        self.cut["rubric"][0]["pass"] += " Accept equivalent currency formatting."
        self.assertEqual(core.status(self.case, self.cut)["state"], "stale")
        models.verify_attempt(self.case, self.cut, attempt)
        self.cut["prompt"] += " Keep it under 200 words."
        with self.assertRaisesRegex(core.TaskError, "stale task inputs"):
            models.verify_attempt(self.case, self.cut, attempt)

    def test_calibration_grades_blind_attempts_and_the_reference(self):
        endpoint = FakeEndpoint()
        attempts = [
            models.attempt(endpoint, self.case, self.cut, "sample-a", "a"),
            models.attempt(endpoint, self.case, self.cut, "sample-b", "b"),
        ]
        with self.assertRaisesRegex(core.TaskError, "different model family"):
            models.critique(endpoint, self.case, self.cut, attempts[0], "sample-a", "a")
        critique = models.critique(endpoint, self.case, self.cut, attempts[0], "sample-b", "b")
        self.assertEqual(critique["proposals"], [])
        self.assertNotIn("reference", endpoint.calls[-1][1])
        report = models.calibrate(endpoint, self.case, self.cut, attempts, "sample-judge")
        self.assertEqual(report["reference"]["score"], 1.0)
        self.assertEqual(report["best_attempt_score"], 2 / 3)
        self.assertEqual(report["headroom"], 0.333333)

    def test_suggest_holds_back_restricted_records_and_keeps_drafts(self):
        self.case["records"][-1]["source"] = "restricted"
        proposal = copy.deepcopy(self.cut)
        proposal["id"] = "second-option"
        endpoint = FakeEndpoint({"cuts": [proposal]})
        generated = models.suggest(endpoint, self.case, "sample-a", 1)
        sent = endpoint.calls[0][1]
        self.assertNotIn("late-receipt", {record["id"] for record in sent["records"]})
        self.assertNotIn("reference", json.dumps(sent))
        self.assertEqual(len(self.case["cuts"]), 1)
        self.assertEqual(core.status(generated, generated["cuts"][-1])["state"], "draft")


class FakeEndpoint:
    def __init__(self, response=None):
        self.calls = []
        self.response = response

    def complete(self, model, instruction, payload):
        self.calls.append((model, payload))
        if self.response is not None:
            return json.dumps(self.response)
        if "judgments" in instruction:
            reference = payload["answer"].startswith("Release $1,776.00")
            return json.dumps({
                "judgments": [
                    {"id": criterion["id"], "passed": reference or index > 0, "reason": "Mock evidence."}
                    for index, criterion in enumerate(payload["rubric"])
                ],
            })
        if "proposals" in instruction:
            return '{"proposals": []}'
        return "This is a mock response."


class StudioTests(unittest.TestCase):
    def test_studio_approval_invalidates_and_checks_conflicts(self):
        with tempfile.TemporaryDirectory() as directory, Studio(directory, 0) as server:
            path = Path(directory) / "invoice-exception.json"
            path.write_bytes((EXAMPLES / path.name).read_bytes())
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://{server.host}"
            path = "/api/cases/invoice-exception"

            def call(route, payload=None):
                if payload is None:
                    request = Request(base + route)
                else:
                    request = Request(base + route, data=core.json_bytes(payload),
                                      headers={"Content-Type": "application/json"})
                with urlopen(request, timeout=5) as response:
                    return response.read()

            try:
                self.assertIn(b"Taskwright Studio", call("/"))
                self.assertEqual(json.loads(call("/api/cases"))["cases"][0]["id"], "invoice-exception")
                draft = json.loads(call(path))
                approved = json.loads(call(path + "/review", {
                    "cut": "payment-release", "decision": "approved", "reviewer": "sample-reviewer",
                    "etag": draft["etag"], "notes": "",
                }))
                self.assertEqual(approved["cuts"]["payment-release"]["state"], "approved")
                self.assertTrue(call(path + "?export=payment-release").startswith(b"PK"))
                with self.assertRaises(HTTPError) as conflict:
                    call(path, {"case": draft["case"], "etag": draft["etag"]})
                conflict.exception.close()
                self.assertEqual(conflict.exception.code, 409)
                approved["case"]["cuts"][0]["prompt"] += " Use a short paragraph."
                changed = json.loads(call(path, {"case": approved["case"], "etag": approved["etag"]}))
                self.assertEqual(changed["cuts"]["payment-release"]["state"], "stale")
                with self.assertRaises(HTTPError) as blocked:
                    call(path + "?export=payment-release")
                blocked.exception.close()
                self.assertEqual(blocked.exception.code, 400)
            finally:
                server.shutdown()
                thread.join()


class ModelTransportTests(unittest.TestCase):
    def test_chat_completions_contract(self):
        calls = []

        class MockProvider(BaseHTTPRequestHandler):
            def do_POST(self):
                calls.append((self.path, self.headers["Authorization"],
                              json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                response = b'{"choices":[{"message":{"content":"mock deliverable"}}]}'
                self.send_response(200)
                self.send_header("Content-Length", str(len(response)))
                self.end_headers()
                self.wfile.write(response)

            def log_message(self, *args):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), MockProvider) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with patch.dict("os.environ", {
                    "TASKWRIGHT_API_BASE": f"http://127.0.0.1:{server.server_port}/v1",
                    "TASKWRIGHT_API_KEY": "mock-token",
                }):
                    endpoint = models.ChatEndpoint()
                    answer = endpoint.complete("mock-model", "Do the work", {"prompt": "Task", "files": {}})
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual(answer, "mock deliverable")
        self.assertEqual(calls[0][0:2], ("/v1/chat/completions", "Bearer mock-token"))
        self.assertEqual(calls[0][2]["model"], "mock-model")
