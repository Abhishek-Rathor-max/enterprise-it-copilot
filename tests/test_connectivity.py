import socket
import ssl
from unittest import TestCase
from unittest.mock import Mock, patch
from urllib.error import URLError

from app.rag.connection import gemini_open
from app.rag.workflow import build_agent


class ConnectionTests(TestCase):
    def test_offline_greeting(self):
        agent = build_agent(None, None)
        for greeting in ("HELLO", "Hi!", "Good morning"):
            self.assertEqual(agent.invoke({"question": greeting})["result"]["source_used"], "direct")

    def test_mixed_question_goes_to_router(self):
        llm = Mock()
        llm.structured.side_effect = RuntimeError("router called")
        with self.assertRaisesRegex(RuntimeError, "router called"):
            build_agent(llm, None).invoke({"question": "Hello, why is VPN down?"})

    @patch("app.rag.connection.time.sleep")
    def test_dns(self, sleep):
        opener = Mock(side_effect=URLError(socket.gaierror(8, "unknown")))
        with self.assertRaisesRegex(RuntimeError, "DNS"):
            gemini_open(opener, None, 5)
        self.assertEqual(opener.call_count, 2)

    @patch("app.rag.connection.time.sleep")
    def test_transient_timeout(self, sleep):
        opener = Mock(side_effect=[TimeoutError(), "ok"])
        self.assertEqual(gemini_open(opener, None, 5), "ok")

    def test_tls(self):
        opener = Mock(side_effect=URLError(ssl.SSLError()))
        with self.assertRaisesRegex(RuntimeError, "TLS"):
            gemini_open(opener, None, 5)
        self.assertEqual(opener.call_count, 1)

    def test_unauthorized_key_can_be_replaced(self):
        from io import BytesIO
        from urllib.error import HTTPError
        import ask
        response = BytesIO(b'{"error":{"message":"SECRET","details":[{"reason":"API_KEY_INVALID"}]}}')
        failure = HTTPError("demo", 401, "Denied", {}, response)
        with patch("sys.argv", ["ask.py","--agent"]), patch("ask.connect") as db, \
             patch("ask.secret", return_value="old"), patch("ask.getpass",return_value="replacement") as prompt, \
             patch("builtins.input",side_effect=["VPN issue","VPN issue",""]), \
             patch("app.rag.basic.urlopen",side_effect=[failure, BytesIO(
                 b'{"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":"{\\"route\\":\\"other\\"}"}]}}]}'
             )]) as send, patch("builtins.print") as output:
            config = db.return_value.get_collection.return_value.config.params.vectors
            config.size, config.distance = 768, "Cosine"
            ask.main()
            prompt.assert_called_once()
            self.assertEqual(send.call_args.args[0].get_header("X-goog-api-key"), "replacement")
            self.assertNotIn("SECRET", str(output.call_args_list))
            self.assertIn("API_KEY_INVALID", str(output.call_args_list))
