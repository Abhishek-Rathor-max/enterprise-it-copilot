import json
from io import BytesIO
from unittest import TestCase
from unittest.mock import Mock, patch, call

from app.rag import prompts
from app.rag.web import search, public_topic
from app.rag.workflow import build_agent

LOCK = "How long will my account be locked?"
STATUS = ["current service status", "outage guidance"]
PUBLIC = "What is the latest Microsoft Teams outage guidance?"
HIT = dict(text="The account may be temporarily locked.", score=.99, section="Passwords",
           source="handbook.md", chunk_id="pass-1")
GOOD = dict(relevant=True, sufficient=True, consistent=True, sources=[1], missing="")
WEAK = dict(GOOD, sufficient=False, missing="Lock duration")
REPLY = dict(answer="Use the identity portal.", sources=[1])


class AgentTests(TestCase):
    def setUp(self):
        self.llm = Mock()
        self.llm.generate.return_value = REPLY
        self.kb = Mock(return_value=[HIT])
        self.web = Mock(return_value=[dict(HIT, source="https://support.microsoft.com/help")])

    def run_case(self, question, route, *outputs):
        self.llm.structured.side_effect = [{"route": route, "web_terms": STATUS if route == "public" else []}, *outputs]
        return build_agent(self.llm, self.kb, self.web).invoke({"question": question})

    def test_greeting_skips_retrieval(self):
        state = self.run_case("Hi", "greeting")
        self.assertEqual(state["result"]["source_used"], "direct")
        self.kb.assert_not_called()
        self.web.assert_not_called()

    def test_high_score_missing_duration_stops(self):
        state = self.run_case(LOCK, "private", WEAK, {"query":"Account lock duration"}, WEAK)
        self.assertEqual(state["result"]["source_used"], "insufficient")
        self.assertEqual(state["result"]["citations"], [])
        self.assertEqual(state["result"]["answer"], "I couldn't find enough information in the company documents. Please contact the IT Service Desk.")
        self.assertEqual(state["trace"][-1], "Insufficient evidence")
        self.assertEqual(state["retries"], 1)
        self.assertEqual(self.kb.call_count, 2)
        self.web.assert_not_called()
        self.llm.generate.assert_not_called()

    def test_rewrite_retrieves_again_and_preserves_question(self):
        q = "Forgot my credentials"
        better = dict(HIT, text="Use the identity portal.")
        self.kb.side_effect = [[HIT], [better]]
        state = self.run_case(q, "private", WEAK, {"query":"Password reset"}, GOOD)
        self.assertEqual(self.kb.call_args_list, [call(q), call("Password reset")])
        self.llm.generate.assert_called_once_with(q, [{"id": 1, "section": "Passwords", "text": better["text"]}])
        self.assertEqual(state["result"]["source_used"], "private_kb")
        calls = self.llm.structured.call_args_list
        self.assertEqual([c.args[0] for c in calls], [prompts.ROUTE, prompts.GRADE, prompts.REWRITE, prompts.GRADE])
        self.assertEqual(calls[-1].args[1]["question"], q)

    def test_good_kb_skips_web(self):
        self.run_case(PUBLIC, "public", GOOD)
        self.web.assert_not_called()

    def test_private_even_if_misrouted(self):
        q = "Our Microsoft Teams outage policy"
        self.run_case(q, "public", WEAK, {"query":q})
        self.web.assert_not_called()
        self.assertEqual(self.kb.call_count, 1)

    def test_web_citation_and_warning(self):
        state = self.run_case(PUBLIC, "public", WEAK, GOOD, REPLY)
        self.web.assert_called_once_with(public_topic(PUBLIC, STATUS))
        result = state["result"]
        self.assertEqual(result["source_used"], "web")
        self.assertIn("External vendor", result["answer"])
        self.assertEqual(result["citations"][0]["source"], "https://support.microsoft.com/help")

    def test_weak_web_retries_kb_once(self):
        state = self.run_case(PUBLIC, "public", WEAK, WEAK, {"query":"Teams service status"}, WEAK)
        self.assertEqual(self.kb.call_count, 2)
        self.assertEqual(self.web.call_count, 1)
        self.assertEqual(state["result"]["source_used"], "insufficient")

    def test_disagreement_and_invalid_ids(self):
        for verdict in [dict(GOOD, consistent=False), dict(GOOD, sources=[4]), dict(GOOD, relevant=False)]:
            state = self.run_case(LOCK, "private", verdict, {"query":""})
            self.assertEqual(state["result"]["source_used"], "insufficient")

    @patch("app.rag.web.urlopen")
    def test_only_fixed_vendor_terms_and_trusted_hosts(self, send):
        send.return_value = BytesIO(json.dumps({"results":[
            {"url":"https://microsoft.com.fake.example","content":"Wrong"},
            {"url":"https://support.microsoft.com/example","content":"Guidance"}]}).encode())
        hits = search("test", public_topic(PUBLIC + " ABC123", STATUS))
        self.assertEqual(len(hits), 1)
        self.assertNotIn(b"ABC123", send.call_args.args[0].data)
        self.assertIsNone(public_topic("Microsoft Teams outage for abc@example.com", STATUS))

    def test_public_intent_without_literal_keywords(self):
        cases = [
            ("How do I enable live captions in Microsoft Teams?", ["enable", "live captions"], "Microsoft Teams"),
            ("Show spoken words on screen in Teams", ["enable", "live captions"], "Microsoft Teams"),
            ("How do I send mail later in Outlook?", ["schedule", "email"], "Microsoft Outlook"),
            ("Split participants into groups in Zoom", ["create", "breakout rooms"], "Zoom"),
        ]
        for question, terms, name in cases:
            with self.subTest(question=question):
                self.web.reset_mock()
                self.llm.reset_mock()
                self.llm.structured.side_effect = [
                    {"route": "public", "web_terms": terms}, WEAK, GOOD, REPLY]
                state = build_agent(self.llm, self.kb, self.web).invoke({"question": question})
                self.web.assert_called_once_with((" ".join([name, *terms]),
                                                  "zoom.us" if name == "Zoom" else "microsoft.com"))
                self.assertEqual(state["result"]["source_used"], "web")
                self.assertEqual([c.args[0] for c in self.llm.structured.call_args_list],
                                 [prompts.ROUTE, prompts.GRADE, prompts.GRADE, prompts.WEB_ANSWER])

    def test_rewrite_cannot_enable_blocked_search(self):
        for route, question, terms in [
            ("public", "Teams captions", []),
            ("public", "Teams captions", ["live captions", "Alice"]),
            ("public", "Teams captions", ["audio"] * 6),
            ("public", "Teams captions for our tenant", ["live captions"]),
            ("public", "Teams captions user@example.com", ["live captions"]),
            ("public", "Teams captions on 192.168.1.1", ["live captions"]),
            ("public", "Teams and Zoom captions", ["live captions"]),
            ("public", "Unknown app captions", ["live captions"]),
            ("private", "Teams captions", ["live captions"]),
        ]:
            with self.subTest(question=question, terms=terms):
                self.llm.structured.side_effect = [
                    {"route": route, "web_terms": terms}, WEAK,
                    {"query": "Microsoft Teams audio instructions"}, WEAK]
                state = build_agent(self.llm, self.kb, self.web).invoke({"question": question})
                self.assertEqual(state["result"]["source_used"], "insufficient")
                self.web.assert_not_called()
