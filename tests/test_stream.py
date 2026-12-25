import json
from audit_report import performance
from io import BytesIO
from unittest.mock import patch

import test_api
from app.rag.basic import INSUFFICIENT


def frame(text, finish=None):
    choice = {"content":{"parts":[{"text":text}]}, "finishReason":finish}
    return b"data: " + json.dumps({"candidates":[choice]}).encode() + b"\n\n"


class StreamTests(test_api.TestCase):
    api = test_api.ApiTests.api

    def events(self, client, q="VPN?"):
        response = client.post("/api/chat/stream", json={"question":q})
        self.assertEqual(response.status_code, 200)
        return [json.loads(line) for line in response.text.splitlines()]

    def test_offline(self):
        client = self.api()
        self.assertEqual(self.events(client,"hello")[-1]["reply"]["source_used"],"direct")
        self.assertEqual(client.post("/api/chat/stream",json={"question":"VPN?"}).status_code,503)

    def run_answer(self, frames):
        client = self.api(GEMINI_API_KEY="fake")
        def decision(obj):
            return BytesIO(json.dumps({"candidates":[{"finishReason":"STOP",
                "content":{"parts":[{"text":json.dumps(obj)}]}}]}).encode())
        with patch("app.rag.vectorstore.GeminiEncoder.embed",return_value=[1.0]*768), patch(
            "app.rag.basic.gemini_open", side_effect=[
                decision({"route":"private","web_terms":[]}),
                decision(dict(relevant=True,sufficient=True,consistent=True,sources=[1],missing="")),
                BytesIO(frames)]) as opener:
            self.assertEqual(client.post("/api/ingest",files={"file":("vpn.md",b"# VPN\nUse MFA.")}).status_code,201)
            events = self.events(client)
            self.assertIn("streamGenerateContent?alt=sse",opener.call_args.args[1].full_url)
            self.audit = client.app.state.audit.db.execute(
                "SELECT outcome,first_preview_ms,citations,chunks FROM copilot_events ORDER BY rowid").fetchall()
            self.metrics = client.app.state.audit.db.execute(
                "SELECT stages_ms FROM request_metrics WHERE cache_status='miss'").fetchone()[0]
            self.client = client
            return events

    def test_stream(self):
        events = self.run_answer(frame('{"sources":[1],"answer":"Use') + frame(' MFA."}',"STOP"))
        self.assertEqual([e["type"] for e in events], ["status"]*4 + ["preview","final"])
        self.assertEqual(self.audit[0], ("completed",None,None,1))
        self.assertIsNotNone(self.audit[1][1])
        self.assertEqual(self.audit[1][2],1)
        self.assertEqual(events[-2]["text"], "Use")
        self.assertEqual(events[-1]["reply"]["answer"], "Use MFA.")
        self.assertIn("generate", self.metrics)
        report = list(performance(self.client.app.state.audit.db))
        self.assertTrue(any("generate.first_frame" in row for row in report))
        self.assertTrue(any("generate.first_json_fragment" in row for row in report))
        self.assertIn("embedding", self.metrics)
        hit = self.client.post("/api/chat", json={"question":"VPN?"}).json()
        self.assertIn("cache hit", hit["trace"][0])
        self.assertEqual(events[-1]["reply"]["citations"][0]["source"],"vpn.md")

    def test_invalid_source(self):
        events = self.run_answer(frame('{"sources":[9],"answer":"secret') + frame('"}',"STOP"))
        self.assertNotIn("secret",str(events))
        self.assertFalse(self.client.app.state.cache.entries)
        self.assertEqual(events[-1]["reply"]["answer"],INSUFFICIENT)

    def test_interrupted(self):
        events = self.run_answer(frame('{"sources":[1],"answer":"Use'))
        self.assertEqual(events[-1]["type"], "error")
        self.assertFalse(self.client.app.state.cache.entries)
        self.assertNotIn("final", [e["type"] for e in events])
