import json
from unittest import TestCase
from unittest.mock import patch

import test_api
from app.services.performance import AnswerCache
from audit_report import performance


class PerformanceTests(TestCase):
    api = test_api.ApiTests.api

    def test_expiration_eviction_and_concurrent_upload(self):
        now = [0]
        cache = AnswerCache(capacity=1, ttl=10, clock=lambda: now[0])
        reply = dict(source_used="private_kb", citations=[1], answer="ok", trace=["sensitive"])
        ticket, _ = cache.lookup("Q")
        cache.store(ticket, reply)
        self.assertNotIn("sensitive", str(cache.lookup("Q")[1]))
        self.assertIsNone(cache.lookup("q")[1])
        now[0] = 10
        self.assertIsNone(cache.lookup("Q")[1])
        cache.store(ticket, reply)
        cache.store(cache.lookup("another")[0], reply)
        self.assertIsNone(cache.lookup("Q")[1])
        cache.invalidate()
        cache.store(ticket, reply)
        self.assertIsNone(cache.lookup("Q")[1])
        for source in ("web","insufficient","direct"):
            cache.store(cache.lookup("Q")[0], dict(reply, source_used=source))
            self.assertIsNone(cache.lookup("Q")[1])

    @patch("app.rag.basic.GeminiGenerator.structured")
    @patch("app.rag.vectorstore.GeminiEncoder.embed",return_value=[1.0]*768)
    def test_shared_cache_and_metrics(self, embed, llm):
        client = self.api(GEMINI_API_KEY="fake")
        def upload(name):
            self.assertEqual(client.post("/api/ingest", files={"file":(name,b"Use MFA.")}).status_code,201)
        upload("VPN.md")
        llm.side_effect = [{"route":"private","web_terms":[]},dict(relevant=True,sufficient=True,consistent=True,
                           sources=[1],missing=""),{"answer":"Use MFA.","sources":[1]}]*3
        q = {"question":"VPN?"}
        first = client.post("/api/chat",json=q).json()
        hit = json.loads(client.post("/api/chat/stream",json=q).text)["reply"]
        self.assertEqual(first["citations"],hit["citations"])
        self.assertEqual(hit["answer"],"Use MFA.")
        self.assertIn("cache hit",hit["trace"][0])
        self.assertEqual((embed.call_count,llm.call_count),(2,3))
        db = client.app.state.audit.db
        lines = list(performance(db))
        self.assertIn("Hit rate 50.0% of 2 lookups",lines)
        self.assertTrue(any(s.startswith("Slow request") and "embedding" in s for s in lines))
        for stage in ("route","embedding","qdrant","kb","grade","generate"):
            self.assertTrue(any(s.startswith(stage+" | 1 calls") for s in lines),lines)
        client.post("/api/chat",json=q,headers={"cache-control":"no-cache"})
        self.assertEqual(llm.call_count,6)
        upload("other.md")
        client.post("/api/chat",json=q)
        self.assertEqual(llm.call_count,9)
        self.assertNotIn("VPN?",str(list(db.iterdump())))
