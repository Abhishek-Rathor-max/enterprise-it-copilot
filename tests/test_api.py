from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient
from qdrant_client import QdrantClient

from app.main import create_app
from app.rag.qdrant_store import ensure_collection


class ApiTests(TestCase):
    def api(self, **settings):
        db = QdrantClient(":memory:")
        ensure_collection(db, "test")
        app = create_app({"QDRANT_COLLECTION":"test", **settings}, lambda: db)
        return self.enterContext(TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50000)))

    def test_offline_health_docs_and_greeting(self):
        client = self.api()
        self.assertEqual(client.get("/docs").status_code, 200)
        self.assertEqual(client.get("/api/health").json()["status"], "degraded")
        self.assertEqual(client.post("/api/chat", json={"question":" Hello "}).json()["source_used"], "direct")
        self.assertEqual(client.post("/api/chat", json={"question":"VPN?"}).status_code, 503)
        self.assertEqual(client.post("/api/ingest", files={"file":("x.txt", b"yes")}).status_code, 503)

    def test_chat_page_and_assets(self):
        client = self.api()
        page = client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Upload document", page.text)
        for path in ["/static/js/app.js", "/static/css/style.css", "/static/icons.svg"]:
            self.assertEqual(client.get(path).status_code, 200)

    def test_document_browser_local_only(self):
        client = self.api()
        self.assertEqual(client.get("/api/documents").json(), [])
        self.assertEqual(client.get("/api/documents", headers={"Origin":"https://example.com"}).status_code, 403)
        self.assertEqual(self.api(APP_ENV="production").get("/api/documents").status_code, 403)

    def test_validation(self):
        client = self.api()
        for invalid in ["    ", "x"*2001, 123]:
            self.assertEqual(client.post("/api/chat",json={"question": invalid}).status_code,422)

    def test_local_upload_checks(self):
        client = self.api(GEMINI_API_KEY="fake")
        self.assertTrue(client.get("/api/health").json()["uploads_enabled"])
        self.assertNotIn("security",client.get("/openapi.json").json()["paths"]["/api/ingest"]["post"])
        for name, code in [("x.exe",415),("../x.txt",415),("empty.md",422)]:
            self.assertEqual(client.post("/api/ingest", files={"file":(name,b"")}).status_code,code)

    def test_other_sites_and_production_cannot_upload(self):
        client = self.api(GEMINI_API_KEY="fake")
        files = {"file": ("x.txt", b"sample")}
        for headers in [{"origin":"https://example.com"},{"host":"example.com"},{"sec-fetch-site":"cross-site"}]:
            self.assertEqual(client.post("/api/ingest",headers=headers,files=files).status_code,403)
        prod = self.api(GEMINI_API_KEY="fake", APP_ENV="production")
        self.assertFalse(prod.get("/api/health").json()["uploads_enabled"])
        self.assertEqual(prod.post("/api/ingest",files=files).status_code,403)

    @patch("app.rag.basic.GeminiGenerator.structured")
    @patch("app.rag.vectorstore.GeminiEncoder.embed",return_value=[1.0]*768)
    def test_upload_to_cited_answer(self, embed, llm):
        client = self.api(GEMINI_API_KEY="fake")
        kwargs = dict(files={"file":("sample.md",b"# Passwords\nUse the identity portal.")},
                      headers={"Origin":"http://127.0.0.1:8000"})
        result = client.post("/api/ingest", **kwargs)
        self.assertEqual(result.status_code,201, result.text)
        self.assertEqual(result.json()["chunks_indexed"],1)
        self.assertEqual(client.post("/api/ingest", **kwargs).status_code,409)
        self.assertEqual(embed.call_count,1)
        self.assertEqual(client.get("/api/health").json()["records"],1)
        llm.side_effect = [{"route":"private","web_terms":[]},dict(relevant=True,sufficient=True,consistent=True,
                           sources=[1],missing=""),{"answer":"Use the identity portal.","sources":[1]}]
        reply = client.post("/api/chat",json={"question":"How do I reset my password?"}).json()
        self.assertEqual(reply["citations"][0]["source"], "sample.md")
        doc, = client.get("/api/documents").json()
        section, = doc["sections"]
        self.assertEqual(doc["name"], reply["citations"][0]["source"])
        self.assertEqual(section["chunk_id"], reply["citations"][0]["chunk_id"])
        self.assertIn("Use the identity portal.", section["text"])
        self.assertNotIn("vector", section)
        self.assertEqual(reply["trace"][-1],"Answer → private_kb")
        self.assertEqual(reply["source_used"],"private_kb")

    @patch("app.rag.basic.GeminiGenerator.structured",side_effect=RuntimeError("secret"))
    def test_redaction(self, llm):
        client = self.api(GEMINI_API_KEY="fake")
        reply = client.post("/api/chat",json={"question":"VPN?"})
        self.assertEqual(reply.status_code,502)
        self.assertNotIn("secret",reply.text)

    def test_terminal_upload(self):
        import ask
        from pathlib import Path
        from tempfile import TemporaryDirectory
        db = QdrantClient(":memory:")
        ensure_collection(db, "test")
        with TemporaryDirectory() as folder:
            doc = Path(folder) / "Support guide.txt"
            doc.write_text("Fictional support instructions.")
            with patch("sys.argv", ["ask.py", "--agent"]), patch("ask.connect", return_value=db), \
                    patch.dict("os.environ", {"QDRANT_COLLECTION":"test", "APP_ENV":"development"}), \
                    patch("ask.secret",return_value="fake") as secret, \
                    patch("builtins.input",side_effect=["/upload", str(doc), ""]), \
                    patch("ask.GeminiEncoder.embed",return_value=[1.0]*768), patch("builtins.print") as output:
                ask.main()
                secret.assert_called_once_with("GEMINI_API_KEY")
                self.assertIn("Added Support guide.txt (1 chunks)", str(output.call_args_list))
