from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient
from app.main import ROOT, create_app
from app.rag.qdrant_store import connect
from container_start import initialize, SAMPLE


class DeploymentTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        copytree(ROOT / "data/sample_kb", self.root / "data/sample_kb")
        self.env = dict(APP_ENV="production", GEMINI_API_KEY="dummy", QDRANT_MODE="local",
                        QDRANT_COLLECTION=SAMPLE, SEED_SAMPLE="true",
                        AUDIT_DB_PATH=str(self.root / "data/runtime/audit.db"))

    def test_unsafe_seed_rejected(self):
        for change in [dict(QDRANT_MODE="server"),dict(GEMINI_API_KEY=""),dict(QDRANT_COLLECTION="other")]:
            with self.assertRaises(ValueError):
                initialize({**self.env, **change}, self.root)
        self.assertFalse((self.root / "data/runtime").exists())

    @patch("app.rag.vectorstore.GeminiEncoder.embed",return_value=[1.0]*768)
    def test_restart_and_guardrails(self, embed):
        initialize(self.env, self.root)
        initialize(self.env, self.root)
        self.assertEqual(embed.call_count,8)
        api = create_app(self.env, lambda: connect(self.root))
        with TestClient(api,base_url="http://127.0.0.1:8010") as client:
            self.assertEqual(client.get("/api/ready").status_code,200)
            self.assertEqual(client.get("/api/health").json()["records"],8)
            self.assertFalse(client.get("/api/health").json()["documents_enabled"])
            self.assertEqual(client.get("/").status_code,200)
            self.assertEqual(client.get("/docs").status_code,404)
            self.assertEqual(client.get("/api/documents").status_code,403)
            self.assertEqual(client.post("/api/ingest",content=b"anything").status_code,403)
            self.assertEqual(client.get("/",headers={"Host":"example.org"}).status_code,400)
            self.assertEqual(client.post("/api/chat",content=b"x"*33000).status_code,413)
            q = {"question":"hello"}
            self.assertEqual(client.post("/api/chat",json=q,headers={"Origin":"https://external.org"}).status_code,403)
            self.assertIn('"type": "final"',client.post("/api/chat/stream",json=q).text)
            for _ in range(19):
                self.assertEqual(client.post("/api/chat",json=q).status_code,200)
            self.assertEqual(client.post("/api/chat/stream",json=q).status_code,429)
            self.assertEqual(client.get("/api/ready").status_code,200)
        self.assertTrue(Path(self.env["AUDIT_DB_PATH"]).exists())

    def test_cloud_demo(self):
        from shutil import copyfile
        copyfile(ROOT / "data/demo_index.json", self.root / "data/demo_index.json")
        env = dict(self.env, CLOUD_DEMO="true", RENDER_EXTERNAL_HOSTNAME="demo.onrender.com")
        with patch("app.rag.vectorstore.GeminiEncoder.embed",side_effect=AssertionError):
            initialize(env, self.root)
        with self.assertRaises(ValueError):
            create_app(dict(env, RENDER_EXTERNAL_HOSTNAME="*"))
        app = create_app(env, lambda: connect(self.root))
        with TestClient(app,base_url="http://demo.onrender.com") as client:
            self.assertEqual(client.get("/api/health").json()["records"],8)
            self.assertEqual(client.get("/api/documents").status_code,403)
            q = {"question":"Hello"}
            for origin in ["https://evil.example","http://demo.onrender.com"]:
                self.assertEqual(client.post("/api/chat", json=q, headers={"Origin":origin}).status_code,403)
            for _ in range(6):
                res=client.post("/api/chat/stream",json=q,headers={"Origin":"https://demo.onrender.com"})
                self.assertIn('"type": "final"',res.text)
            self.assertEqual(client.post("/api/chat",json=q).status_code,429)

    def test_stale_cloud_snapshot(self):
        from shutil import copyfile
        copyfile(ROOT / "data/demo_index.json", self.root / "data/demo_index.json")
        with (self.root / "data/sample_kb/company_it_handbook.md").open("a") as f:
            f.write("Changed policy.")
        with self.assertRaisesRegex(ValueError,"stale"):
            initialize(dict(self.env,CLOUD_DEMO="true"), self.root)
