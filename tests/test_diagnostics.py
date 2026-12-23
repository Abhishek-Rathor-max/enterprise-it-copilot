import json
from io import BytesIO
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError

from app.rag.basic import GeminiGenerator, SCHEMA
from app.services.performance import measure, timings


class DiagnosticsTests(TestCase):
    def setUp(self):
        self.samples = []
        token = timings.set(self.samples)
        self.addCleanup(timings.reset, token)
        self.llm = GeminiGenerator("private-key")

    def stream(self, responses):
        with patch("app.rag.basic.urlopen", side_effect=responses) as opener, measure("generate"):
            self.llm.structured("prompt", {"question":"private-question"}, SCHEMA, preview=lambda _: None)
        return opener.call_count

    @patch("app.rag.connection.time.sleep")
    def test_timeout_then_headers(self, sleep):
        frame = {"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":"{}"}]}}]}
        response = BytesIO(b"data: " + json.dumps(frame).encode() + b"\n")
        self.assertEqual(self.stream([TimeoutError("private-error"), response]), 2)
        self.assertEqual([k for k,v in self.samples], [
            "gemini.generate.open_1.timeout","gemini.generate.retry_wait",
            "gemini.generate.open_2.headers","gemini.generate.first_frame",
            "gemini.generate.first_json_fragment","gemini.generate.body","generate"])
        self.assertNotIn("private-", str(self.samples))

    def test_http_status(self):
        with self.assertRaises(RuntimeError):
            self.stream([HTTPError("secret",429,"secret",{},BytesIO(b"{}"))])
        self.assertEqual(self.samples[0][0],"gemini.generate.open_1.http_429")
        self.assertNotIn("secret", str(self.samples))

    def test_read_timeout_no_retry(self):
        class SlowBody(BytesIO):
            def __iter__(self):
                raise TimeoutError()
        with self.assertRaises(TimeoutError):
            self.stream([SlowBody()])
        self.assertIn("gemini.generate.read_timeout", str(self.samples))
        self.assertNotIn("retry_wait",str(self.samples))
