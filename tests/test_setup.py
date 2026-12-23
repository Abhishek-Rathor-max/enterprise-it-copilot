import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

import httpx
from dotenv import dotenv_values

from setup_keys import configure
from check_web import verify
from app.rag.web import trusted_url


class SetupTests(TestCase):
    def test_create_keep_rotate(self):
        path = Path(self.enterContext(TemporaryDirectory())) / ".env"
        configure(path, Mock(side_effect=["test-gemini","test-tavily"]))
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        with path.open("a") as f:
            f.write("OTHER_SETTING=unchanged\n")
        configure(path, Mock(side_effect=["","rotated-key"]))
        self.assertEqual(dict(dotenv_values(path)), dict(GEMINI_API_KEY="test-gemini",
            TAVILY_API_KEY="rotated-key", ENABLE_WEB="true", OTHER_SETTING="unchanged"))

    def test_invalid_input_preserves_file(self):
        path = Path(self.enterContext(TemporaryDirectory())) / ".env"
        path.write_text("ENABLE_WEB=false\n")
        with self.assertRaises(ValueError):
            configure(path, Mock(side_effect=["test","TAVILY_API_KEY=secret"]))
        self.assertEqual(path.read_text(),"ENABLE_WEB=false\n")

    def test_citation_validation(self):
        for url in ("https://fake.test@microsoft.com", "https://microsoft.com.attacker.com",
                    "http://microsoft.com", "https://microsoft.com:8080", "https://fake.test\\@microsoft.com"):
            self.assertFalse(trusted_url(url,"microsoft.com"))

    @patch("builtins.print")
    def test_web_check(self, output):
        reply = dict(trace=["Tavily → 1 vendor excerpts"],source_used="web",
                     citations=[{"source":"https://support.microsoft.com/help"}])
        def handler(request):
            if request.url.path == "/api/health":
                return httpx.Response(200,json=dict(records=8,gemini_configured=True,web_enabled=True))
            return httpx.Response(200,text=json.dumps(dict(type="final",reply=reply))+"\n")
        with httpx.Client(transport=httpx.MockTransport(handler), base_url="http://test") as client:
            verify(client)
            self.assertIn("support.microsoft.com",str(output.call_args_list))
            reply["citations"][0]["source"]="https://bad.invalid"
            with self.assertRaisesRegex(RuntimeError,"domain"):
                verify(client)
            reply["trace"]=["Tavily unavailable"]
            with self.assertRaisesRegex(RuntimeError,"unavailable"):
                verify(client)
