# HR Agent: Groq + FastAPI + Streamlit

A runnable capstone project extending the original streaming chatbot into a
tool-calling HR assistant. Uses Groq's native tool-calling API directly; no
LangChain or LangGraph dependency is required. The backend streams token deltas
and tool activity to Streamlit using server-sent events (SSE).

## Included

- Multi-step agent loop: the model selects a tool, receives the result, and
  decides whether to call another tool or answer. Six tool rounds / twelve
  calls maximum, followed by a final answer without tools.
- Public web search through Tavily (optional API key).
- Uploaded CSV analysis using pandas: summary, missing values, grouped counts,
  sum, mean, minimum and maximum. Up to 50,000 rows / 100 columns.
- Arithmetic with a Python AST allowlist. No `eval`, `exec`, shell, imports,
  powers, loops or arbitrary Python REPL. This is a deliberate scope limit;
  use an isolated remote code sandbox if your trainer specifically requires
  general Python execution.
- Optional RAG: lexical retrieval over uploaded TXT, Markdown and text PDFs,
  returning filename/chunk citations. No embeddings, vector database or OCR.
  Turning RAG off blocks both policy search and direct document reading.
- Session-scoped file upload, Markdown report creation and download.
- Email drafts with optional report attachment. Sending is a separate,
  human-confirmed UI action, disabled until SMTP is configured.
- Fictional employee CSV and HR policy for a quick demonstration.
- API bearer token, optional shared frontend password, input validation,
  upload limits, tool budgets, and tests with mocked external services.

## Structure

```text
hr-agent/
  src/
    app.py                Streamlit interface
    sse_backend.py        FastAPI endpoints
    agent.py              Groq streaming/tool loop
    tools.py              Validated tool implementations
    config.py             Environment configuration
  samples/
    employees.csv
    hr_policy.md
  tests/
  .env.example
  .gitignore
  requirements.txt
  requirements-dev.txt
  requirements-tested.txt
  TEST_RESULTS.md
```

## Run locally in VS Code (Windows PowerShell)

Extract the ZIP and open the `hr-agent` folder in VS Code. Use Python 3.12.
Run these commands from the folder containing `requirements.txt`:

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

If your PowerShell policy blocks activation, you can use
`venv\Scripts\python.exe` instead of `python` in the commands below; activation
is not required to use a virtual environment.

Edit `.env` and fill in:

```dotenv
GROQ_API_KEY=your_groq_key
MODEL_NAME=llama-3.3-70b-versatile
APP_API_TOKEN=paste_the_random_token_generated_above
BACKEND_BASE_URL=http://127.0.0.1:8000
```

Use the model above initially, or another tool-capable model available to your
Groq account. The default has been checked against Groq's model documentation.
Provider quotas, model availability and your account permissions still apply.
Do not paste real keys in chat or commit `.env`.

**Terminal 1: start the backend**

```powershell
python -m uvicorn sse_backend:app --app-dir src --host 0.0.0.0 --port 8000
```

**Terminal 2: start the frontend** (same project folder)

```powershell
.\venv\Scripts\Activate.ps1
python -m streamlit run src/app.py
```

Open http://localhost:8501. Click **Check backend connection**, then **Load
fictional sample files**. The backend home page is http://127.0.0.1:8000 and API
documentation is http://127.0.0.1:8000/docs. Protected API requests require the
Authorization header; the Streamlit frontend supplies it automatically.

## Demonstration prompts

1. `List the files available in this session.`
2. `Using employees.csv, count employees by department.`
   Expected: Engineering 4, Finance 2, HR 2, Sales 2.
3. `Calculate average salary by department using employees.csv, then create a report. Do not assume a currency.`
   Expected means: Engineering 115000, Finance 92500, HR 72500, Sales 82500.
   Download the report from **Reports → Prepare → Download report**.
4. Enable **policy retrieval (RAG)**, then ask:
   `According to hr_policy.md, how many annual leave days are available and what is the carry-forward rule? Cite the source.`
   Expected: 24 days, carry forward up to 5, use by 31 March, with a file/chunk citation.
5. Disable RAG and ask the policy question again. The agent must say document
   retrieval is disabled rather than claiming to look up the policy. Prior
   chat messages remain in the conversation; this switch cannot erase facts
   already discussed. Start a new chat for a clean comparison.
6. `Calculate (125000 * 12) / 100000.` Expected: 15.
7. If Tavily is configured: `Search the web for employee retention practices and include source links.`
8. `Draft an email to hr@example.com summarising our findings and attach the report we just created. Do not send it.`
   Inspect the draft in the sidebar. `example.com` is a placeholder; use a real
   recipient only for a deliberate live send test.

## Optional web search

Set `TAVILY_API_KEY` on the backend and restart it. Without a key, the agent
reports that search is unavailable; CSV analysis, reports, document retrieval
and drafts still work. Public search queries go to Tavily. Uploaded text and
chat/tool context used for answers go to Groq. Use fictional data for the demo.

## Optional email sending

Set these on the backend, then restart:

```dotenv
EMAIL_ENABLED=true
SMTP_HOST=your_smtp_server
SMTP_PORT=587
SMTP_SECURITY=starttls
SMTP_USER=your_smtp_username
SMTP_PASSWORD=your_smtp_password
SMTP_FROM=your_authorised_sender@example.com
```

Use your provider's documented credentials and sender requirements. For implicit
TLS, use `SMTP_SECURITY=ssl` and the provider's SSL port, commonly 465.
Drafting does not require SMTP configuration. The agent cannot call the send
endpoint. The user must review recipient, subject, body and attachment, select
the confirmation checkbox, and click **Send this email**.

After a successful send, that draft cannot be sent again. A network failure
after sending begins records `sending_or_delivery_unknown`; inspect the sent
mailbox before creating another draft. SMTP acceptance does not prove final
recipient delivery. Report attachments are hashed at draft creation and checked
again before sending.

## Deploy on Render

Copy these files into your existing repository at its root (the directory
containing `src` and `requirements.txt`), or create a new repository. Do not add
an extra `hr-agent/` nesting level unless you also set Root Directory to it.
Keep your real `.env`, virtual environment and runtime `workspace/` out of Git.
If replacing files in your existing project, back up that project first.

```powershell
git status
git add src samples tests .gitignore .env.example README.md requirements.txt requirements-dev.txt requirements-tested.txt TEST_RESULTS.md
git commit -m "Add HR tool-calling agent and Streamlit interface"
git push
```

Create/update two Render Web Services against the same repository:

| Field | Backend | Frontend |
|---|---|---|
| Root Directory | Blank if files are at repo root | Blank if files are at repo root |
| Build Command | `pip install -r requirements.txt` | `pip install -r requirements.txt` |
| Start Command | `uvicorn sse_backend:app --app-dir src --host 0.0.0.0 --port $PORT` | `streamlit run src/app.py --server.address 0.0.0.0 --server.port $PORT` |

Environment variables:

| Variable | Backend | Frontend |
|---|---|---|
| `GROQ_API_KEY` | Your Groq key | Not needed |
| `MODEL_NAME` | `llama-3.3-70b-versatile` | Not needed |
| `APP_API_TOKEN` | Your generated random token | Exactly the same token |
| `BACKEND_BASE_URL` | Not needed | `https://demoagenticai-backend.onrender.com` |
| `FRONTEND_PASSWORD` | Not needed | Set a shared demo password if publicly reachable |
| `TAVILY_API_KEY` | Optional | Not needed |
| SMTP variables | Optional | Not needed |

**Important migration:** this version uses `BACKEND_BASE_URL`, without `/stream`.
The frontend adds endpoint paths automatically. Remove the earlier
`BACKEND_STREAM_URL` setting to avoid confusion. If you create a differently
named backend, substitute its actual URL.

Set the Render Python version to a supported Python 3.12 patch release.
Keep one Uvicorn process (no `--workers` option) for this demo, because email
locks and active-session guards are in process memory. Backend `/` supports GET
and HEAD for health checks. Allow the backend to finish deploying before
testing the frontend. If your service is waking up slowly, retry **Check backend
connection** after it is ready; requests have finite timeouts.

## Storage and scope limits

- This is a training application, not a production HR system. It has a shared
  application token and optional shared frontend password, not per-user identity,
  enterprise authorisation, audit retention or a rate-limiting gateway.
- UUID workspaces separate normal browser sessions. Anyone holding the shared
  backend token and a session ID can access that session; this is not tenant
  isolation. Do not use real employee data without an appropriate design review.
- Files live on the backend filesystem. Configure durable storage for persistence;
  ephemeral instances may lose uploads, drafts and reports on restart/redeploy.
  A new browser session may also lose the old workspace ID and conversation.
  Conversation history is in Streamlit session memory, not a database.
- New chat creates a new workspace ID; old files are not automatically deleted.
  The backend operator must manage retention. Reports/drafts and total sessions
  have no global storage quota; do not expose an unlimited public demo.
- Uploaded files: 5 MiB each; 20 files / 20 MiB per session. Text extraction:
  100000 characters per file; PDFs: 100 pages. Retrieval inspects those extracted
  characters only. No OCR. No semantic retrieval or reranking.
- CSV results show at most 50 groups and identify truncation. Chat history is
  limited to 40 messages / 40000 characters; start a new chat when asked.
- Markdown reports and plain-text emails only. File deletion, arbitrary file
  paths, shell commands, unrestricted Python and agent-triggered email sending
  are not implemented.
- Prompt instructions tell the model to treat retrieved content as untrusted;
  this is not a guarantee against prompt injection. Tool arguments and actual
  file access are independently validated in application code.
- This SSE format includes `event` fields (`token`, `tool_start`, `tool_result`,
  `warning`, `error`, `done`). Use the included frontend and backend together;
  the old frontend's `[DONE]` parser is not compatible. There is no `/generate`
  compatibility endpoint in this version.

## Tests

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

External Groq, Tavily and SMTP calls are mocked in automated tests. Run the
demonstration prompts above with your credentials to validate live integrations.
`requirements-tested.txt` records direct runtime versions used in this delivery;
the normal requirements use bounded ranges to allow compatible updates.

## Primary API references

- Groq tool-calling lifecycle: https://console.groq.com/docs/tool-use/overview
- Default model: https://console.groq.com/docs/model/llama-3.3-70b-versatile
- Tavily search: https://docs.tavily.com/documentation/api-reference/endpoint/search
- Render binding requirements: https://render.com/docs/web-services
