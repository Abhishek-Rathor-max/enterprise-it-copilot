"""Bounded, private-first Step 5 workflow."""
from datetime import datetime, timezone
from typing import Literal, TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.rag import prompts
from app.services.performance import measure
from app.rag.basic import SCHEMA, answer, validate_answer
from app.rag.web import SEARCH_TERMS, public_topic


class Decision(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class Route(Decision):
    route: Literal["greeting", "private", "public", "other"]
    web_terms: list[str] = Field(json_schema_extra={
        "items": {"type": "string", "enum": list(SEARCH_TERMS)}, "maxItems": 5,
    })


class Grade(Decision):
    relevant: bool
    sufficient: bool
    consistent: bool
    sources: list[int]
    missing: str


class Rewrite(Decision):
    query: str


class State(TypedDict, total=False):
    streaming: bool
    question: str
    query: str
    route: str
    retries: int
    web_used: bool
    topic: tuple[str, str] | None
    hits: list
    origin: str
    missing: str
    good: bool
    trace: list[str]
    result: dict


def is_greeting(text):
    normalized = " ".join(text.casefold().split()).strip(" .!?,")
    return normalized in {"hello", "hi", "hey", "hello there", "good morning",
                          "good afternoon", "good evening", "thanks", "thank you"}


def build_agent(llm, lookup, web_search=None):
    def decide(schema, prompt, **payload):
        raw = llm.structured(prompt, payload, schema.model_json_schema())
        try:
            return schema.model_validate(raw)
        except ValidationError:
            raise RuntimeError("Invalid Gemini decision. Please retry.") from None

    def route(s):
        q = s["question"].strip()
        if not 1 <= len(q) <= 2000:
            raise ValueError("Please enter a question of 1–2000 characters.")
        decision = Route(route="greeting", web_terms=[]) if is_greeting(q) else decide(Route, prompts.ROUTE, question=q)
        trace = [f"Route → {decision.route}"]
        topic = None
        if decision.route == "public":
            topic = public_topic(q, decision.web_terms)
            if not web_search:
                trace.append("Vendor search disabled")
            elif not topic:
                trace.append("Vendor search skipped by router or privacy checks")
        return dict(question=q, query=q, route=decision.route, retries=0, web_used=False,
                    topic=topic, trace=trace)

    def direct(s):
        text = ("Hello! How can I help with IT today?" if s["route"] == "greeting"
                else "I can help with IT support questions.")
        return {"result": dict(answer=text, citations=[], source_used="direct")}

    def kb(s):
        hits = lookup(s["query"])
        scores = ", ".join(f"{h['section']} ({h['score']:.3f})" for h in hits)
        return dict(hits=hits, origin="private_kb", trace=s["trace"] + ["Qdrant → " + (scores or "no matches")])

    def grade(s):
        hits = s["hits"]
        evidence = [{"id": i, "section": h["section"], "text": h["text"]}
                    for i, h in enumerate(hits, 1)]
        verdict = (decide(Grade, prompts.GRADE, question=s["question"], passages=evidence,
                          source=s["origin"], date_utc=datetime.now(timezone.utc).date().isoformat())
                   if hits else Grade(relevant=False, sufficient=False, consistent=True,
                                      sources=[], missing="No passages available"))
        ids = list(dict.fromkeys(verdict.sources))
        good = bool(verdict.relevant and verdict.sufficient and verdict.consistent
                    and not verdict.missing.strip() and ids and all(1 <= i <= len(hits) for i in ids))
        label = "GOOD" if good else "WEAK"
        reason = (f"relevant={verdict.relevant}, sufficient={verdict.sufficient}, "
                  f"consistent={verdict.consistent}")
        trace = s["trace"] + [f"{s['origin']} → {label} ({reason})"]
        return dict(good=good, missing=verdict.missing[:300], trace=trace,
                    hits=[hits[i-1] for i in ids] if good else [])

    def next_step(s):
        if s["good"]:
            return "generate"
        if s["topic"] and not s["web_used"] and web_search:
            return "web"
        return "rewrite" if s["retries"] < 1 else "stop"

    def web(s):
        try:
            hits = web_search(s["topic"])
            message = f"Tavily → {len(hits)} vendor excerpts"
        except RuntimeError:
            hits, message = [], "Tavily unavailable"
        return dict(hits=hits, origin="web", web_used=True, trace=s["trace"] + [message])

    def rewrite(s):
        query = decide(Rewrite, prompts.REWRITE, question=s["question"],
                       previous_query=s["query"], missing=s["missing"]).query.strip()
        if len(query) > 2000 or query.casefold() == s["query"].casefold():
            query = ""
        return dict(query=query, retries=s["retries"]+1,
                    trace=s["trace"] + [f"Rewrite → {query or 'no useful change'}"])

    def generate(s):
        external = s["origin"] == "web"
        prefix = "External vendor guidance. Confirm company policy with IT.\n" if external else ""

        def preview(partial):
            checked = validate_answer(partial, s["hits"])
            if checked["citations"]:
                get_stream_writer()({"type": "preview", "text": prefix + checked["answer"]})

        class Generator:
            def generate(self, question, passages):
                if not external and not s.get("streaming"):
                    return llm.generate(question, passages)
                prompt = prompts.WEB_ANSWER if external else prompts.ANSWER_SYSTEM
                schema = SCHEMA
                options = {}
                if s.get("streaming"):
                    prompt += '\nWrite sources first, then answer. If unsupported, return {"sources":[],"answer":""}.'
                    schema = {**SCHEMA, "properties": {k: SCHEMA["properties"][k] for k in ("sources", "answer")},
                              "required": ["sources", "answer"]}
                    options["preview"] = preview
                return llm.structured(prompt, {"question": question, "passages": passages}, schema, **options)

        result = answer(s["question"], s["hits"], Generator())
        if result["citations"] and external:
            result["source_used"] = "web"
            result["answer"] = prefix + result["answer"]
        return {"result": result, "trace": s["trace"] + ["Answer → " + result["source_used"]]}

    def stop(s):
        return {"result": answer(s["question"], [], llm), "trace": s["trace"] + ["Insufficient evidence"]}

    stages = {"route": "Understanding your question…", "kb": "Searching company documents…",
              "grade": "Checking the evidence…", "web": "Searching vendor guidance…",
              "rewrite": "Refining the search…", "generate": "Writing the answer…"}

    def report(node):
        def run(state):
            if state.get("streaming") and node.__name__ in stages:
                get_stream_writer()({"type": "status", "text": stages[node.__name__]})
            with measure(node.__name__):
                return node(state)
        return run

    graph = StateGraph(State)
    for node in (route, direct, kb, grade, web, rewrite, generate, stop):
        graph.add_node(node.__name__, report(node))
    graph.add_edge(START, "route")
    graph.add_conditional_edges("route", lambda s: "direct" if s["route"] in ("greeting", "other") else "kb")
    graph.add_edge("kb", "grade")
    graph.add_edge("web", "grade")
    graph.add_conditional_edges("grade", next_step)
    graph.add_conditional_edges("rewrite", lambda s: "kb" if s["query"] else "stop")
    for node in ("direct", "stop", "generate"):
        graph.add_edge(node, END)
    return graph.compile()
