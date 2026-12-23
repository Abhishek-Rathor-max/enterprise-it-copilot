# Enterprise IT Copilot

[![Copilot checks](https://github.com/Abhishek-Rathor-max/enterprise-it-copilot/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Abhishek-Rathor-max/enterprise-it-copilot/actions/workflows/ci.yml)
[**Open the live demo ↗**](https://enterprise-it-copilot-y0zn.onrender.com/) · [Architecture](#architecture) · [Quick start](#quick-start) · [Build history](#build-history) · [Evaluation](#evaluation) · [Deployment](#deployment)

An IT support assistant for **NovaRetail**, a fictional company. It searches the company handbook first, checks whether the evidence answers the question, and cites the sections it uses. When information is missing, a LangGraph workflow decides whether to retry retrieval, consult an approved vendor or refer the employee to IT.

**Python · FastAPI · LangGraph · Gemini · Qdrant · Tavily · SQLite · Docker · Render**

## Try three questions

Open **Decision trace** below a reply to see the route, retrieved sections, similarity scores, evidence grades and any retry.

| Ask the copilot | What to look for |
| --- | --- |
| What is the minimum password length at NovaRetail? | **14 characters**, cited to [Password Reset Policy](data/sample_kb/company_it_handbook.md#password-reset-policy). |
| How many minutes is my account locked after five failed logins? | The policy mentions a temporary lock but gives no duration. The agent should refer the user to IT without guessing a number. |
| How can someone troubleshoot microphone and audio problems in Microsoft Teams? | If internal evidence is weak, the agent can search Microsoft sources and label the answer as external guidance. |

> **Public demo** — Use fictional questions only. The demo runs on Render’s free plan and may take a minute to wake up. Its two sample documents are read-only. The local development version also supports document uploads.

## Architecture

FastAPI serves the browser interface and runs one compiled agent per process. LangGraph controls the order of operations. Gemini handles language decisions and embeddings, while the application enforces retry limits, source selection and citation checks.

```mermaid
flowchart TD
    UI["Browser chat"] <-->|"Question and streamed events"| API["FastAPI"]
    API -->|"Timing and outcome"| Audit[("SQLite audit log")]
    API -->|"Eligible local requests"| Cache["Exact answer cache"]
    API -->|"Cache miss or bypass"| Agent["LangGraph agent"]
    Agent -->|"Route, grade, rewrite, answer"| LLM["Gemini Flash-Lite"]
    Agent -->|"Embed and search"| Retrieval["Retrieval"]
    Agent -->|"Eligible public topics"| Web["Tavily vendor search"]
    Retrieval --> Embed["Gemini Embedding 2"]
    Retrieval --> DB[("Qdrant")]
```

### How the agent decides

The [workflow](app/rag/workflow.py) runs the same evidence check after every retrieval. Both private and public IT questions start in Qdrant. A greeting can finish immediately, and unrelated requests receive an IT scope reminder.

```mermaid
flowchart TD
    A["Question"] --> B{"Route"}
    B -->|"Greeting or unrelated"| C["Direct reply"]
    B -->|"Private or public IT"| D["Retrieve top 3 internal sections"]
    D --> E{"Evidence sufficient?"}
    E -->|"Yes"| F["Generate from selected passages"]
    F --> G{"Valid answer and source IDs?"}
    G -->|"Yes"| H["Final answer with citations"]
    G -->|"No"| I["Refer to IT Service Desk"]
    E -->|"No"| J{"Eligible unused web search?"}
    J -->|"Yes"| K["Fetch up to 3 vendor excerpts"]
    K --> E
    J -->|"No"| L{"Useful rewrite still available?"}
    L -->|"Yes, once"| D
    L -->|"No"| I
```

**The retry returns to retrieval.** It does not re-index documents or change the original question. There is at most one reformulation and one vendor search per request. An empty or unchanged rewrite stops the loop. A provider error follows a separate error path so a connection failure is never presented as a missing company policy.

#### Why a high similarity score can still produce no answer

For the lockout question above, one live run retrieved the right section twice.

| Attempt | Top section | Cosine similarity | Relevant | Sufficient | Consistent |
| --- | --- | ---: | :---: | :---: | :---: |
| Original question | Password Reset Policy | 0.694 | Yes | No | Yes |
| Rewritten search | Password Reset Policy | 0.691 | Yes | No | Yes |

Qdrant ranks passages by cosine similarity. **A score of 0.694 does not mean the answer is 69.4% likely to be correct.** The [grader](app/rag/prompts.py) receives the original question and numbered passages without their scores. A passing grade requires relevance, sufficiency, consistency, no remaining information gap and at least one valid supporting passage ID.

The handbook gives the failed-attempt threshold but omits the requested number of minutes. The second retrieval still lacked that fact, so the chatbot returned its standard fallback.

> I couldn't find enough information in the company documents. Please contact the IT Service Desk.

#### Web fallback and citation checks

- **Privacy gate.** [Vendor search](app/rag/web.py) requires a public route, weak internal evidence, an enabled search provider and one recognized product. Private markers such as account details, email addresses and company policy terms block the search.
- **Restricted queries.** Tavily receives predefined search terms for Microsoft Teams, Microsoft 365, Outlook, Google Meet or Zoom. Supported topics cover service status and connection or audio/video issues. The raw employee question is never forwarded to Tavily.
- **Evidence checks.** The agent grades vendor excerpts separately. The server accepts HTTPS links on the selected vendor domain or its subdomains, then maps model-selected IDs back to retrieved records. This checks source identity. It cannot guarantee that a page is current or every claim is correct.
- **Streaming.** The UI shows progress as stages run. A draft can appear once the evidence passes and the partial response contains valid source IDs. Only a complete response is finalized. An interrupted stream clears the draft and offers a retry.

### How documents become searchable

```mermaid
flowchart TD
    A["Markdown, TXT, PDF or DOCX"] --> B["Extract sections and source metadata"]
    B --> C["Split long sections into overlapping chunks"]
    C --> D["Embed heading and text with Gemini"]
    D --> E["Validate and normalize 768 values"]
    E --> F["Upsert into Qdrant and read back"]
    E -->|"Fictional sample only"| G["Versioned vector snapshot"]
    G -->|"Cloud startup"| F
    F --> H["Searchable passages with source IDs"]
```

The [ingestion pipeline](app/services/ingestion.py) prefers paragraph, line, sentence and word boundaries. Each chunk contains at most **800 characters** with up to **100 characters of overlap** within a section. Metadata includes the filename, heading, chunk index, offsets, content hash and PDF page when available.

[Qdrant storage](app/rag/qdrant_store.py) checks vector dimensions and verifies saved points by reading them back. Stable IDs make repeated indexing predictable. Shortening or deleting a source still requires stale-chunk cleanup. Scanned PDFs need OCR, which is outside the current parser.

## Quick start

### Run locally with Python

Use Python 3.14 to match the CI and Docker environments. These commands assume macOS or Linux.

```bash
git clone https://github.com/Abhishek-Rathor-max/enterprise-it-copilot.git
cd enterprise-it-copilot
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python preview_ingestion.py
python -m unittest discover -s tests
```

The preview and offline tests require no provider credentials. To use live retrieval, run the following commands. Both scripts can prompt for a Gemini key if one is missing.

```bash
python ingest_sample_kb.py
python run.py
```

Open [localhost:8000](http://127.0.0.1:8000/). The first command sends the fictional sample text to Gemini and indexes eight chunks. The second starts the app. Stop the server before running another process against the same local Qdrant directory.

<details>
<summary><strong>Save keys, enable Tavily or run the terminal agent</strong></summary>

Run `python setup_keys.py` to save both keys at hidden prompts and enable web fallback. For Gemini alone, copy [.env.example](.env.example) to `.env` if that file does not already exist, set `GEMINI_API_KEY` and leave `ENABLE_WEB=false`. Restart the application after changes.

| Setting | Purpose |
| --- | --- |
| `GEMINI_API_KEY` | Embeddings and generation. The default generation model is `gemini-3.1-flash-lite`. |
| `ENABLE_WEB` and `TAVILY_API_KEY` | Set the flag to `true` and supply the key to enable restricted vendor search. |
| `QDRANT_MODE` and `QDRANT_COLLECTION` | Local storage by default. Server mode requires `QDRANT_URL` over HTTPS and `QDRANT_API_KEY`. |
| `AUDIT_DB_PATH` | Defaults to `data/runtime/audit.db`. |

The setup helper creates an owner-only plaintext file. Keep it out of Git, logs and screenshots. For a remote collection, run `python ingest_sample_kb.py --server` separately. Local collections do not synchronize automatically.

With the API stopped, use `python ask.py --retrieve-only` to inspect rankings, `python ask.py --agent` for the full workflow, or `python ask.py --agent --web` for vendor fallback.

</details>

### Run with Docker

With Docker Compose running and `GEMINI_API_KEY` available through the shell or `.env`, start the preview in the foreground.

```bash
docker compose up --build
```

Open [localhost:8010](http://127.0.0.1:8010/). The first start embeds the fictional guides. A named volume keeps the index and audit database across restarts. Use `docker compose stop` to stop the service. On macOS, `./step10.1.command` combines key setup, Docker startup and a live vendor-search check after the Python setup above.

## Build history

| Step | What changed | How we checked it |
| --- | --- | --- |
| 1. Define the support task | Built a fictional [handbook](data/sample_kb/company_it_handbook.md) and [service desk runbook](data/sample_kb/service_desk_runbook.md). | Chose policy, troubleshooting and missing-information questions with known outcomes. |
| 2. Parse documents | Added heading-aware chunking, page references and DOCX table extraction. | Tested long unbroken text, overlap, PDF pages and DOCX structure. |
| 3. Index the corpus | Used Gemini Embedding 2 and local Qdrant with cosine search. | Verified eight stored vectors, repeat indexing and incompatible collection rejection. |
| 4. Establish basic RAG | Retrieved three passages and built citations from selected IDs. | Compared ranked sections with the expected policy and rejected out-of-range IDs. |
| 5. Add agent decisions | Separated routing, grading, rewriting and generation into [versioned prompts](app/rag/prompts.py). | Tested conflicting evidence, missing details and private questions misclassified as public. |
| 6–7. Build the app | Added FastAPI, local uploads, a browser UI and streamed responses. | Tested upload-to-answer retrieval, citation navigation and interrupted streams. |
| 8–9. Measure and optimize | Added SQLite audit events, per-stage timers and exact response caching. | Measured first preview separately from completion and tested invalidation during an in-flight request. |
| 10. Package the service | Added a non-root Docker image, Compose, health checks and optional Tavily search. | Restarted with persistent data and tested a Microsoft Teams question against live vendor results. |
| 11. Deploy the demo | Added GitHub Actions, a portable sample index and a Render Blueprint. | Built the image in CI, loaded the index offline and tested public HTTPS responses. |

### What went wrong and how we responded

| Problem | Diagnosis and change |
| --- | --- |
| Two parser tests were skipped | Package installation had failed. We installed the PDF and DOCX dependencies and reran the full suite before building retrieval on top of it. |
| Pinecone setup and Groq key creation blocked development | Qdrant ran locally without a database account. Gemini handled both embeddings and generation with one credential. Tavily remained optional. |
| A related passage could invite a misleading partial answer | The lockout example exposed the difference between relevance and sufficiency. We removed the partial-answer fallback and required support for every essential detail. |
| A 45-second reply made the whole pipeline look slow | Stage timers isolated most of the delay to generation. We added per-attempt diagnostics and measured time to the first displayable preview. See the measurements below. |
| Docker kept requesting credentials and web search stayed off | The launcher prompted before checking saved settings, and Compose forced search off. The launcher now reads runtime configuration and a [live check](check_web.py) verifies the vendor response path. |
| A public deployment could expose local uploads or lose its index | The image includes only the two fictional guides and their [vector snapshot](data/demo_index.json). The cloud service rebuilds Qdrant on startup and blocks uploads and document browsing. |
| The first public browser response was interrupted | Retrying returned the correct handbook answer. A separate public API request also succeeded. The original interruption remains unexplained. |

## Evaluation

**70 automated tests** passed locally and in the [initial GitHub Actions run](https://github.com/Abhishek-Rathor-max/enterprise-it-copilot/actions/runs/51332850617). The suite uses real local Qdrant storage and simulated provider responses. CI also builds the Docker image and starts the sample index with networking disabled.

### Live regression sample

One [five-question run](evaluate.py) used the local API and live Gemini with web search disabled. It covered password length, VPN software, incident priority, an unspecified lockout duration and a greeting.

| Check | Observed result | What it measures |
| --- | ---: | --- |
| Expected outcome | 5/5 | Internal answer, abstention or direct reply |
| Retrieval Hit@3 | 3/3 | Expected section present among the first three internal results |
| Citation match | 3/3 | Answer cites the expected section |
| Required fact | 3/3 | Answer includes 14, NovaSecure or P1 as appropriate |
| No citations expected | 2/2 | Greeting and abstention have no citations |
| Median end-to-end time | 7.04 s | All five requests, including the greeting |

The sample is intentionally small. A fact match checks for a required term and can miss contradictory wording. These results do not establish general accuracy or claim-level faithfulness.

### Diagnosing latency

Two successful local requests illustrate why timing each stage matters.

| Measurement | Faster request | Slower request |
| --- | ---: | ---: |
| Routing | 1.29 s | 0.54 s |
| Query embedding | 0.61 s | 0.63 s |
| Qdrant lookup | 10 ms | 10 ms |
| Evidence grading | 0.70 s | 1.42 s |
| Generation | 1.52 s | 42.42 s |
| First displayable preview | 3.89 s | 44.81 s |
| **Total** | **4.16 s** | **45.04 s** |

Generation accounted for **94%** of the slower request. Its first preview appeared just 226 ms before completion. The original logs could not distinguish provider delay from a network retry. After we added [attempt-level timing](app/rag/connection.py), a **separate failed request** recorded two roughly 40-second timeouts with a one-second wait between them. Provider latency remains variable.

For repeated questions, the [local cache](app/services/performance.py) stores up to 128 completed, cited internal answers for five minutes. Matching trims outer whitespace and preserves case and punctuation. Upload writes invalidate entries and prevent older in-flight answers from repopulating the cache. In an isolated test, 30 repeats had a **1.04 ms median** and made no further model calls. This measures local cache hits with simulated providers. Docker and Render bypass this cache.

<details>
<summary><strong>Reproduce the checks and read the audit report</strong></summary>

Run the local API with only the two sample guides and `ENABLE_WEB=false`. In a second terminal with the virtual environment active, run the commands below. The evaluation bypasses the cache and uses Gemini quota.

```bash
python evaluate.py
python audit_report.py
```

For the Docker preview with both keys configured, run `python check_web.py` from the host and `docker compose exec copilot python audit_report.py` for container metrics.

The [audit layer](app/services/audit.py) records outcomes, source types, timing, rewrite counts and citation counts. It omits question text, answers, filenames and credentials. A streamed request can return HTTP 200 and still end with an error event. Check the recorded outcome.

- `kb` includes embedding and database lookup. Adding these subtotals again double-counts retrieval.
- `open_1.headers` measures the wait through response headers. A timeout, retry wait and second open identify a transport retry.
- `first_frame` and `first_json_fragment` are measured from receipt of headers. A model fragment may contain only source IDs.
- First preview is measured from request start until the API has displayable answer text. It excludes browser rendering and may be absent for a single complete response.

</details>

## Deployment

[GitHub Actions](.github/workflows/ci.yml) runs the tests and Docker checks. The [Render Blueprint](render.yaml) targets `main` and requests automatic deployment after checks pass.

```mermaid
flowchart LR
    A["Push to main"] --> B{"Tests and image build pass?"}
    B -->|"No"| C["Inspect CI logs"]
    B -->|"Yes"| D["Render deploy"]
    E["Runtime secrets"] --> D
    F["Sample snapshot"] --> D
    D --> G["HTTPS demo"]
```

| Capability | Local Python | Docker preview | Public Render demo |
| --- | --- | --- | --- |
| Knowledge base | Sample and local uploads | Isolated sample volume | Eight sample vectors restored at startup |
| Upload and browse | Loopback only | Disabled | Disabled |
| Exact response cache | Enabled | Disabled | Disabled |
| Audit history | Local SQLite | Named volume | Ephemeral SQLite |
| Chat rate limits | Development only | 20 per minute | 6 per minute and 60 per rolling day |

The limits are shared per process and reset on restart. They cannot enforce a billing cap. The public demo has no employee authentication. Real company data would require identity checks, document permissions, durable audit storage and provider spending controls.

<details>
<summary><strong>Deploy a fork on Render</strong></summary>

1. Connect your fork as a Blueprint using [render.yaml](render.yaml). Keep the free plan and `main` branch.
2. Supply `GEMINI_API_KEY` and `TAVILY_API_KEY` through Render’s secret fields. Use separate demo credentials and configure provider limits.
3. Check `/api/ready` and `/api/health`. Expect eight records with uploads disabled. Readiness checks configuration and storage. Send a test question to verify model access.
4. If the fictional guides change, run `python build_demo_index.py` locally and review the snapshot before committing it. The current generator expects exactly eight sections. Cloud startup checks model identity, section names and content hashes against the packaged documents.

</details>

## API reference

| Endpoint | Purpose |
| --- | --- |
| `GET /api/health` | Report record count and enabled features without calling Gemini |
| `GET /api/ready` | Return 503 if the key or indexed content is missing |
| `POST /api/chat` | Return one JSON reply with answer, source type, citations and trace |
| `POST /api/chat/stream` | Stream newline-delimited JSON events for status, preview, final answer or error |
| `POST /api/ingest` | Add a local Markdown, TXT, PDF or DOCX file up to 10 MiB and 50 chunks |
| `GET /api/documents` | Browse local indexed sections without exposing vectors |

```bash
curl -N http://127.0.0.1:8000/api/chat/stream \
  -H 'Content-Type: application/json' \
  -d '{"question":"Which VPN client should I install?"}'
```

Questions are limited to 2,000 characters. Each turn is processed independently. Recent chats live in the current browser tab until refresh or close. Gemini receives questions and selected passages, plus extracted document text during live indexing. Only use data you are authorized to send.

## Code map

| Area | Start here |
| --- | --- |
| HTTP service and UI | [Application](app/main.py) · [Routes](app/api/routes.py) · [Browser client](static/js/app.js) |
| Agent and retrieval | [Graph](app/rag/workflow.py) · [Prompts](app/rag/prompts.py) · [Answer validation](app/rag/basic.py) · [Vendor search](app/rag/web.py) |
| Indexing | [Parsers](app/services/ingestion.py) · [Embeddings](app/rag/vectorstore.py) · [Qdrant](app/rag/qdrant_store.py) |
| Observability | [Audit events](app/services/audit.py) · [Timers and cache](app/services/performance.py) · [Report](audit_report.py) |
| Delivery | [Tests](tests/) · [Dockerfile](Dockerfile) · [Compose](compose.yaml) · [Cloud startup](container_start.py) |
