from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import test_api
from audit_report import report
from evaluate import CASES, score


class AuditTests(TestCase):
    api = test_api.ApiTests.api

    def test_persist_safe_metadata(self):
        path = Path(self.enterContext(TemporaryDirectory())) / "audit.db"
        client = self.api(AUDIT_DB_PATH=str(path), GEMINI_API_KEY="fake-secret")
        client.post("/api/chat",json={"question":"hello"})
        with patch("app.rag.basic.GeminiGenerator.structured", side_effect=RuntimeError("private-error")):
            client.post("/api/chat/stream",json={"question":"private-question"})
        client.post("/api/ingest",files={"file":("private-file.exe",b"private-content")})
        with closing(sqlite3.connect(path)) as db:
            rows = db.execute("SELECT http_status,outcome,source FROM copilot_events ORDER BY rowid").fetchall()
            self.assertEqual(rows, [(200,"completed","direct"),(200,"error",None),(415,"error",None)])
            self.assertEqual(len(report(db)),3)
            sql = str(list(db.iterdump()))
            for marker in ("private-", "fake-secret", "hello", "How can I help"):
                self.assertNotIn(marker,sql)

    def test_scoring(self):
        sample = dict(source_used="private_kb", answer="14 characters",
                      citations=[{"section":"Handbook > Password Reset Policy"}],
                      trace=["Qdrant → Handbook > Password Reset Policy (0.750)"])
        self.assertTrue(all(score(CASES[0], sample).values()))
        sample.update(answer="16 characters",citations=[{"section":"VPN Access"}])
        self.assertEqual(score(CASES[0],sample),dict(outcome=True,**{"hit@3":True},citation=False,fact=False))
        self.assertFalse(score(CASES[3],sample)["outcome"])
