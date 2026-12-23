"""Read-only aggregate report for the local administrator."""
import json
from collections import defaultdict
from statistics import mean
import os
import sqlite3
from contextlib import closing
from pathlib import Path

from dotenv import load_dotenv


def report(db):
    return db.execute("""SELECT endpoint, outcome, COALESCE(source,'-'), COUNT(*),
        ROUND(AVG(duration_ms)), ROUND(AVG(first_preview_ms)), SUM(COALESCE(retries,0))
        FROM copilot_events GROUP BY endpoint, outcome, source ORDER BY endpoint, outcome""").fetchall()


def performance(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='request_metrics'").fetchone():
        return
    samples = defaultdict(list)
    counts = defaultdict(list)
    for cache, stages, duration in db.execute("""SELECT cache_status, stages_ms, duration_ms
            FROM request_metrics JOIN copilot_events ON event_id=id WHERE cache_status IS NOT NULL"""):
        counts[cache].append(duration)
        for stage, duration in json.loads(stages):
            if not stage.startswith("gemini."):
                samples[stage].append(duration)
    for status, values in sorted(counts.items()):
        yield f"Cache {status} | {len(values)} requests | average total {mean(values):.2f} ms"
    if counts:
        eligible = len(counts["hit"]) + len(counts["miss"])
        if eligible:
            yield f'Hit rate {len(counts["hit"])/eligible:.1%} of {eligible} lookups'
    for stage, values in sorted(samples.items(), key=lambda item: -mean(item[1])):
        yield f"{stage} | {len(values)} calls | average {mean(values):.2f} ms | max {max(values):.2f} ms"

    for utc, outcome, total, stages in db.execute("""
            SELECT finished_utc, outcome, duration_ms, stages_ms FROM request_metrics
            JOIN copilot_events ON event_id=id
            WHERE cache_status IN ('miss','bypass') AND source IS NOT 'direct'
            ORDER BY duration_ms DESC LIMIT 5"""):
        parts = " | ".join(f"{stage} {ms} ms" for stage, ms in json.loads(stages) if stage != "kb" and not stage.startswith("gemini."))
        yield f"Slow request {utc} UTC | {outcome} | total {total} ms | {parts}"


    for utc, outcome, total, preview, stages in db.execute("""
            SELECT finished_utc, outcome, duration_ms, first_preview_ms, stages_ms
            FROM request_metrics JOIN copilot_events ON event_id=id
            WHERE stages_ms LIKE '%"gemini.%' AND cache_status IS NOT NULL
            ORDER BY copilot_events.rowid DESC LIMIT 5"""):
        yield f"Gemini request {utc} UTC | {outcome} | total {total} ms | first preview {str(preview)+' ms' if preview is not None else 'none'}"
        for name, ms in json.loads(stages):
            if name.startswith("gemini."):
                yield f"  {name[7:]} {ms} ms"


if __name__ == "__main__":
    root = Path(__file__).resolve().parent
    load_dotenv(root / ".env", interpolate=False)
    path = root / os.getenv("AUDIT_DB_PATH", "data/runtime/audit.db")
    if not path.is_file():
        raise SystemExit("Start the updated server to initialize the audit database.")
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as db:
        print("Endpoint | Outcome | Source | Requests | Avg ms | Avg preview ms | Rewrites")
        for row in report(db):
            print(" | ".join("-" if v is None else str(v) for v in row))
        for line in performance(db):
            print(line)
