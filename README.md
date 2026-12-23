# Enterprise IT Support Agentic RAG Copilot

NovaRetail is a fictional company. The goal is to answer employees' IT support questions using trusted internal documents, with external web search as a controlled fallback for public information.

## Step 7 — Local chat interface

After indexing the sample documents, stop any other process using local Qdrant.
Run `./step7.command` from this folder on macOS and enter the Gemini key in Terminal if prompted.
Open [IT Support](http://127.0.0.1:8000/). Stop the server with Control-C.

- Choose **Upload document** to index a fictional PDF with selectable text, DOCX, TXT or Markdown file up to 10 MiB. Gemini receives the extracted text. Local uploads require no admin password.
- Use **Knowledge base** to browse saved documents. Click an internal citation to open the indexed passage. Expand **Decision trace** to see retrieval scores, grading and any retry.
- Recent chats disappear when you refresh or close the tab. Each question is processed independently. Indexed documents persist in local Qdrant.
- Keep this demo on loopback. Production mode disables upload and document browsing.

### Streaming chat

The browser posts the same question to `/api/chat/stream`. Each line is a JSON event.
`status` reports the active step. After evidence grading, `preview` replaces the
draft with the answer so far when the source IDs are valid. If Gemini sends
the IDs last or returns one chunk, the answer may appear all at once.
Only `final` commits the reply with citations and trace. An `error` or
disconnection clears the draft. Keep response buffering disabled on any reverse proxy.
The original `POST /api/chat` still returns a single JSON reply.

## Development status

Step 3 includes Gemini API embeddings and local Qdrant indexing. The two sample Markdown documents produce eight chunks. Step 4 retrieves ranked sections and asks Gemini for a cited answer. Tests use real local Qdrant and simulated provider responses. Tests cover Markdown, plain text, selectable PDF text with page numbers, and DOCX headings and tables. Install the parser dependencies before running the full suite.

## Architecture

- FastAPI serves the web UI and API endpoints.
- LangGraph routes questions, retrieves evidence, evaluates it and retries when necessary.
- Gemini 3.1 Flash-Lite generates answers using the same API key as Gemini Embedding 2.
- Gemini Embedding 2 creates 768-dimensional embeddings for Qdrant.
- Optional Tavily searches use fixed vendor topics and restricted domains.
- SQLite stores API audit metadata.
- Docker will package the application for deployment.

## Project layout

| Directory | Purpose |
|---|---|
| app/api | FastAPI routes |
| app/core | Application settings and logging |
| app/rag | Retrieval, agent state and LangGraph workflow |
| app/services | Document ingestion and audit logging |
| data/sample_kb | Fictional company knowledge base |
| static | Browser CSS and JavaScript |
| templates | HTML templates |
| tests | Automated tests |

## Local setup

On macOS:

```bash
python3 -m venv .venv
source .venv/bin/activate
python --version
```

Install parser dependencies when package access is available:

```bash
python -m pip install -r requirements.txt
```

Markdown and plain text work with the Python standard library; PDF and DOCX parsing require the packages above. Compatible framework and deployment Python versions will be validated as dependencies are added.

Preview the local knowledge base without API keys:

```bash
python preview_ingestion.py
python preview_ingestion.py --show-text
python -m unittest discover -s tests -v
```

The loader preserves Markdown heading paths, uses a maximum of 800 characters per chunk body and overlaps consecutive chunks within a long section by 100 characters. Source, section, document ID, chunk index and character offsets are attached to every chunk; PDF chunks also include a page number. Stable chunk IDs allow repeatable ingestion. Step 3 validates the dimension and normalizes each embedding. PDF parsing extracts selectable text; scanned images require a separate OCR feature.

When integrating online services, copy the example configuration to a local secrets file:

```bash
cp .env.example .env
```

Fill in credentials locally. Keep the secrets file out of Git.

## Step 3 — index the sample handbook

Run `./step3.command` from the project directory on macOS. It installs dependencies, runs tests including a temporary Qdrant disk test with synthetic vectors, and prompts for GEMINI_API_KEY if needed. The prompt hides the key and does not save it. Only use fictional sample text with the free API. Google receives each heading and chunk.

Local Qdrant requires no database account. The sample collection `novaretail_gemini2_768` stores normalized 768-dimensional vectors with cosine distance under `data/runtime/qdrant`. The loader reads back each point and checks the vector, source text and metadata. Repeated IDs update existing points. Removing stale chunks after deleting or shortening documents is outside this sample loader. Only one process should access this local directory at a time.

For deployment, use a persistent Qdrant server with TLS and authentication. Set QDRANT_URL, QDRANT_API_KEY and optionally QDRANT_COLLECTION, then run `python ingest_sample_kb.py --server`. This separately indexes the sample data on the server. Local files are not synced automatically. Configure server backups and access controls before production use.

The older `./step3-local.command` uses SQLite for a separate snapshot. It is optional.

## Step 4 — ask the handbook

Run `./step4.command` on macOS after Step 3. Enter your Gemini key once at the hidden prompt, or set GEMINI_API_KEY in the environment. Press Return on an empty question to exit. For retrieval alone run `./step4.command --retrieve-only`. Use `python ask.py` from an activated environment on other platforms. Add `--server` for the configured HTTPS Qdrant server.

Try “How do I connect to the company VPN from home?” and check that the VPN section is cited. Try “What is the annual travel budget?” to check abstention. Use fictional data. Gemini embeds the question, then receives the question and up to three retrieved passages for generation by default. Change this with `--top-k 1` through `--top-k 10`.

Cosine similarity ranks candidates and is not a confidence percentage. The app validates citation IDs against the returned sections. It cannot guarantee that every generated claim is supported. This stage has no web search or agent loop.

## Step 5 — private-first LangGraph agent

Run `./step5.command` with a Gemini key. The launcher uses the existing Qdrant collection. Try “Hello”, “How do I reset my password?” and “How many minutes does the account lock last?”. Check the terminal trace for direct routing, cited answers and abstention respectively.

The router classifies the original request. The grader sees the original question and passage text without cosine scores. A GOOD decision requires relevance, sufficiency, consistency, no missing facts and valid supporting passage IDs. Only selected passages reach the answer prompt. A weak result can trigger one rewrite, which returns to Qdrant. Empty or identical rewrites stop early. The original question remains the target of grading and generation. The terminal prints decisions and retrieval scores, not internal model reasoning.

For optional public vendor fallback run `./step5.command --web` with a Tavily API key. Only public requests matching the fixed topics in `app/rag/web.py` can trigger a search. Supported products include Microsoft Teams, Outlook, Microsoft 365, Zoom and Google Meet. Supported topics cover outage guidance and connection or audio/video issues. Only predefined search strings go to Tavily. External excerpts are graded separately and answers carry a warning and URLs. A public search runs at most once. Live outages need current evidence.

Use only fictional data. Gemini receives questions and passages. A retry consumes additional API quota. The test suite simulates provider decisions and cannot measure live grading accuracy.

## Development milestones

1. Project foundation
2. Document loading, chunking and metadata
3. Embedding and Qdrant ingestion
4. Basic RAG
5. LangGraph workflow with controlled fallback
6. FastAPI backend
7. Web interface and streaming
8. Audit logging and evaluation
9. Request timing and exact answer caching
10. Deployment safeguards and Docker

## Prompt quality

Keep each LLM task's versioned system instructions in `app/rag/prompts.py`. Define the task, trusted evidence, uncertainty behavior and expected output. Keep user input and retrieved content separate from system instructions. Test normal cases, missing evidence, conflicts and attempts to override instructions. Explain important prompt decisions at each step.

For a live answer check, ask about the minimum password length (14 characters), then the exact account lock duration (unspecified). Check that the second answer abstains even when the question asks the assistant to guess. Check cited sections for factual support. Offline tests verify request structure and fallback behavior only.

## Step 6 — local FastAPI backend

Exit any running Step 4 or 5 CLI first. Local Qdrant allows one process to access its directory. Run `./step6.command` on macOS. Enter the Gemini key once if prompted. A blank key enables offline greetings only. The launcher keeps entered secrets in memory. Open http://127.0.0.1:8000/docs to try the API. Stop the server with Control+C.

| Method | Path | Behavior |
|---|---|---|
| GET | /api/health | Counts records and reports configuration. Degraded means the key or records are missing. No Gemini call. |
| POST | /api/chat | Accepts JSON with a question of 1–2000 characters. Returns answer, source_used, citations and trace. |
| POST | /api/ingest | Accepts a multipart file without a password on the local development server. Only upload fictional data. |

In the docs select POST /api/chat, then Try it out. Enter `{"question":"How do I reset my password?"}` and select Execute. The private workflow still retries once and abstains on insufficient evidence.

For uploads, open POST /api/ingest, select Try it out, choose a file and click Execute. The local Step 5 terminal chatbot also supports `/upload` followed by a file path. Run one launcher at a time. Password-free uploads are disabled for production and remote Qdrant. Anyone using the local app can add content to its shared collection. Files are limited to 10 MiB and 50 chunks. Supported formats are MD, TXT, PDF and DOCX. Existing filenames return 409. Parsed text goes to Gemini and verified records persist in the active Qdrant collection. A failed verification can require inspecting the collection before retrying.

This is a loopback development server. Chat and health are unauthenticated and traces can contain question details. Keep it private until access controls, traffic limits and deployment safeguards are in place. Optional server storage uses QDRANT_MODE=server. Web fallback requires ENABLE_WEB=true and a Tavily key.


## Step 8 — Audit logging and RAG evaluation

Restart the local server with `./step8.command` after stopping the previous process.
All launchers that use the updated FastAPI app include auditing. Existing terminal
sessions and earlier requests are outside its scope.

Run `.venv/bin/python audit_report.py` to summarize the local SQLite table
`copilot_events` in `AUDIT_DB_PATH` (default `data/runtime/audit.db`).
It records one event for each chat, streamed chat or upload request. Fields
include an ID, UTC completion time, endpoint, HTTP status, outcome, source type,
timing, rewrite count, citation or chunk counts and prompt versions.
The preview time measures the first answer preview on the server. It excludes
progress messages and stays blank when the answer arrives in one piece.
An HTTP 200 stream can still have an error outcome. The database excludes raw
text, filenames, credentials and decision traces. Runtime write failures log
a warning without blocking the reply. This local demo has no automatic retention
limit or tamper protection. Restrict access and set retention before deployment.

Run `.venv/bin/python evaluate.py` against the local server on port 8000 with
the original two sample files, Gemini configured and web search off. This uses
live Gemini quota and sends fictional questions and retrieved excerpts.
Evaluation calls count as normal API traffic. Run on an isolated sample collection.
The script prints case results and median end-to-end latency. Exit codes are
0 for all checks passed, 1 for a failed check and 2 for an incomplete API run.

Three answerable questions check whether the expected section appears in the
first top three results, whether it is cited, and whether the answer includes
a required fact. Two more cases check abstention on a missing duration and
direct greeting handling. These are regression checks, not estimates of general
accuracy or semantic faithfulness. Run `.venv/bin/python -m unittest discover -s tests`
for offline checks without API usage.


## Step 9 — Request timing and exact answer caching

Restart with `./step9.command` to load the updated API. Both chat endpoints
share up to 128 internal answers in memory for five minutes from insertion.
Matching preserves case and punctuation after trimming outer whitespace.
An exact hit returns the final answer with citations immediately. Its decision
trace identifies the cache hit. Greetings, web answers, incomplete generations
and insufficient evidence are never stored. Upload writes invalidate all
entries, including pending insertions from an earlier collection version.
The cache is shared within the single local development workspace. Remote
Qdrant and production mode bypass it. Restarting clears memory. Send
`Cache-Control: no-cache` to bypass lookup and storage, as evaluate.py does.

Run `.venv/bin/python audit_report.py` in a second terminal for cache hits,
misses, average and maximum stage durations and the five slowest uncached
requests. The request_metrics table links timings to audit events without
storing query text. Repeated stages are measured independently. The kb
stage includes embedding and Qdrant time, so avoid adding it to those
subtotals. Qdrant time includes waiting for the database lock. The slow
request breakdown omits kb to avoid double counting. Timings start with
the updated server and cannot explain earlier requests retroactively.

### Gemini latency diagnostics

Restart with `./step9.command` and use `.venv/bin/python audit_report.py` after
uncached requests. The last five requests with Gemini timing data include
ordered measurements. Prior records have no provider-level detail.

- `open_1.headers` measures the start of the HTTP call through receiving response
  headers, including network setup and any provider wait before headers.
- `open_1.timeout`, `retry_wait` and `open_2.headers` together identify a
  timeout followed by a successful retry. An HTTP status such as `http_429`
  identifies a provider response. Embeddings may separately retry HTTP errors.
- `first_frame` and `first_json_fragment` measure elapsed time from headers to
  the first stream data and first visible-model JSON fragment respectively.
  Both are included in `body`. The JSON can start with source IDs.
- First preview is measured from request start until the API has displayable text.
  It can be absent if the entire answer arrives together. It excludes browser rendering.
- `read_timeout` means headers already arrived. The app does not retry a partial stream.
  Error labels contain no raw provider message. Nested timers overlap.

## Step 10 — Private Docker preview

This is a single-machine preview with fictional documents. Keep the published port on
loopback. The application has no employee authentication. Do not expose it through
a public proxy or tunnel.

1. Start Docker Desktop with Compose v2. From the project directory run
   `./step10.command`. Enter the Gemini key at the hidden prompt, or export
   `GEMINI_API_KEY` before launch. The launcher passes it as a runtime environment
   variable. Anyone with access to the Docker daemon can inspect that environment.
   Avoid sharing unredacted Compose configuration or container inspection output.
2. On first startup the application embeds the two sample Markdown files using
   Gemini and verifies the eight records in a dedicated Qdrant collection.
   This uses Gemini quota. Future starts reuse the verified volume when the sample
   signature and record count match.
3. Open [Docker preview](http://127.0.0.1:8010/) after startup. Check
   [readiness](http://127.0.0.1:8010/api/ready) for a populated collection and
   configured key. This probe does not call Gemini or validate the key.
4. To read aggregate diagnostics in a second terminal, run
   `docker compose exec copilot python audit_report.py` in the project directory.
   Stop with Control-C. The named volume retains the Docker audit data and index.
   Removing that volume deletes both.

Compose publishes only on 127.0.0.1. The preview runs one non-root worker with a
read-only root filesystem, writable runtime volume and temporary directory. Requests
must use localhost or 127.0.0.1. Production mode disables API docs, uploads,
document browsing and the development cache. The preview accepts 20 chat requests
per rolling minute across all clients, with a fixed body length up to 32 KiB.
Citations still identify sources. Use `./step9.command` on port 8000 for the
password-free local document workflow. The two instances have separate data.

Before any shared rollout, add identity and document access controls, TLS,
per-user quotas, audit retention, managed secrets and a tested backup procedure.
The current host allowlist and origin checks are scoped to the local preview.

## Step 10.1 — Persistent local credentials and vendor fallback

With Docker Desktop running, stop any attached Step 10 session with Control-C and
run `./step10.1.command` in this folder. The hidden prompts take just the two key
values. Press Return to retain a previously saved key. The setup writes
GEMINI_API_KEY, TAVILY_API_KEY and ENABLE_WEB=true to a local plaintext .env
with mode 0600. Other settings are preserved. Git and Docker build exclusions
cover .env. Keep secrets out of chat, screenshots, logs and shared folders.
The Docker daemon and users with Docker access can inspect runtime environment
variables. Use managed secrets when moving to a shared host.

Setup recreates the local Docker preview in the background, preserving the named
volume, waits for readiness, then sends one fictional Teams question to the
streaming endpoint. This can use provider quota. A successful check confirms
a web response with HTTPS citations on the expected vendor domain. It does
not fetch cited pages or independently verify every claim. The script reports
when the agent skips search, the provider fails or the evidence is insufficient.
Run `.venv/bin/python check_web.py` to repeat the live check without re-entering
keys. Use `docker compose stop` and `docker compose up -d` for later restarts.
If changing keys, rerun setup. Shell environment variables can override .env
during normal launches. To disable searches set ENABLE_WEB=false in .env
and recreate the service with `docker compose up -d --force-recreate`.

The Step 9 local launcher also reads .env on restart. The Docker preview uses
only its isolated sample collection. Only fixed public vendor search terms go
to Tavily. The question and evidence still go to Gemini. Never use private data
in this demo.

## Step 11 — Public portfolio demo on Render

The private repository contains two fictional IT guides and eight corresponding
Gemini vectors. Cloud startup recreates the read-only sample collection in local
Qdrant from data/demo_index.json. No laptop database, CV or cloud database
credentials are needed. After changing the sample guides run
`.venv/bin/python build_demo_index.py` locally and review the updated snapshot.
Only the two named Markdown files should contain fictional text.

Connect this private repository to Render as a Blueprint using render.yaml.
Choose the free plan and set GEMINI_API_KEY and TAVILY_API_KEY in Render's
secret fields. Use separate demo credentials with provider quota limits.
The public demo sends questions and passages to Gemini. Tavily sees fixed vendor
search terms when eligible. Never paste a key in a GitHub file or issue.
The service uses the assigned onrender.com host and PORT. GitHub Actions runs
the test suite and a Docker build before automatic updates from main.

Check /api/ready and /api/health over HTTPS. Expect eight records, no uploads
and no document browser. Test the minimum password length and a public Teams
microphone question. Review citations. Free instances can sleep and lose local
files. The sample corpus survives through its versioned snapshot, while SQLite
audit history and in-process counters reset with instance replacement.
The demo has a shared six-question minute limit and 60 questions per rolling
day per process. These limits do not cap billing. This unauthenticated service
is for fictional portfolio data only. Use managed persistence, identity controls
and external traffic limits before deploying any real enterprise collection.
