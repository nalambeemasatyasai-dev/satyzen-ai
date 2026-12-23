# Satyzen AI — Beginner-Friendly Architecture Guide

Welcome! If you are new to **FastAPI**, **MCP (Model Context Protocol)**, **LangGraph**, **APScheduler**, or **PostgreSQL**, this guide walks through how every piece of Satyzen AI works together.

---

## 1. High-Level Picture

```
[ React + Vite Frontend (port 5173) ]
         │  HTTP JSON + Server-Sent Events (SSE)
         ▼
[ FastAPI Backend (port 8000) ]
   ├── Auth & Security (Argon2 passwords, JWT tokens, Fernet encryption)
   ├── LLM Provider Layer (Groq API streaming & tool calling)
   ├── MCP Client Manager (discovers tools, validates inputs, checks permissions)
   │      ├── Workspace MCP Server (Gmail, Calendar, Tasks, Summarize, Notify)
   │      └── Utility stdio MCP Server (JSON-RPC subprocess for time & cron math)
   ├── Workflow Planner + LangGraph Engine (multi-step execution + approval gates)
   └── APScheduler Background Worker (runs scheduled workflows 24/7 even if browser is closed)
         │
         ▼
[ PostgreSQL 17 Database (port 5432) ]
```

---

## 2. Purpose of Every Important Folder

### Root (`e:\Satyzen AI`)
- `backend/`: All Python server code, AI integration, MCP layer, database models, migrations, and tests.
- `frontend/`: The React + TypeScript + Tailwind CSS user interface built with Vite.
- `docs/`: Architecture explanations, credential guides, and open-source foundation analysis.

### Backend (`backend/app/`)
- `app/main.py`: Entrypoint that creates the FastAPI app, enables CORS for the frontend, checks PostgreSQL on startup, and launches APScheduler.
- `app/core/`:
  - `config.py`: Reads environment variables safely from `backend/.env` (never exposed to the frontend).
  - `database.py`: Creates the async SQLAlchemy connection pool to PostgreSQL.
  - `security.py`: Hashes passwords with **Argon2id**, creates **JWT** login tokens, and encrypts Google OAuth tokens with **Fernet (AES)** before saving them to PostgreSQL.
- `app/models/`: SQLAlchemy classes defining our **12 PostgreSQL tables**:
  - `users`: User accounts and preferences (`preferred_model`, `theme`, `timezone`).
  - `conversations` & `messages`: Chat threads and message history (including saved tool calls & workflow draft cards).
  - `connected_integrations` & `oauth_credentials`: Connected Google Workspace accounts and **encrypted** OAuth access/refresh tokens.
  - `workflows`, `workflow_steps`, `workflow_schedules`: Structured automations, ordered tool steps, and 5-field cron schedules.
  - `tasks`: User to-dos with priority, due dates, and reminder timestamps.
  - `execution_records`, `approval_requests`, `notifications`: Execution history (with unique `idempotency_key` preventing duplicate runs), human confirmation requests, and delivered alerts.
- `app/schemas/`: Pydantic models that validate incoming JSON requests and outgoing JSON responses.
- `app/api/routes/`: Clean HTTP endpoints split by domain (`auth`, `chat`, `workflows`, `tasks`, `integrations`, `mcp`, `activity`).
- `app/services/`: Business logic kept completely separate from HTTP routes:
  - `llm/`: Swappable AI provider interface (`LLMProvider`) + `GroqProvider` + `OpenAICompatibleProvider`.
  - `mcp_layer/`: Genuine MCP Server (`server.py`), standalone `stdio` MCP Server (`utility_stdio_server.py`), and `MCPManager` (`manager.py`).
  - `integrations/`: Official Google OAuth 2.0, Gmail API, and Google Calendar API clients.
  - `workflows/`: `planner.py` (Natural Language -> JSON workflow), `graph.py` (LangGraph execution graph), `engine.py` (idempotency & logging).
  - `scheduler/service.py`: APScheduler `AsyncIOScheduler` synced with PostgreSQL `workflow_schedules`.

### Frontend (`frontend/src/`)
- `lib/api.ts`: Sends authenticated `Authorization: Bearer <token>` requests and reads real-time Server-Sent Event (`SSE`) token streams.
- `context/`: React contexts for Dark/Light theme and user authentication state.
- `components/`: Reusable UI pieces (`AppShell`, `MessageBubble`, `WorkflowDraftCard`, `StatusBadge`, `ToastContext`).
- `pages/`: The 6 main views: `ChatPage`, `WorkflowsPage`, `TasksPage`, `IntegrationsPage`, `ActivityPage`, `SettingsPage`.

---

## 3. How Frontend & Backend Communicate

1. When you sign in, FastAPI returns a signed **JWT access token**.
2. The React frontend stores the token and sends it in `Authorization: Bearer <token>` on every API request.
3. In Vite development mode, calls to `/api/v1/...` are proxied cleanly to `http://127.0.0.1:8000/api/v1/...`.
4. During AI Chat, the frontend uses `fetch()` with a `ReadableStream` reader (`streamSSE`) to display tokens word-by-word as Groq streams them, plus real-time badges whenever an MCP tool runs.

---

## 4. How an AI Instruction Becomes an Automated Workflow

Suppose you type:
> *"Every morning at 8 AM, check my important emails, prepare a summary of my calendar and notify me."*

1. **Intent & Planning (`planner.py`):** Satyzen feeds your instruction + the list of discovered MCP tools to Groq in strict JSON mode. The AI returns:
   - Trigger: `scheduled` (`0 8 * * *`, "Every day at 8:00 AM")
   - Step 1: `gmail_list_important`
   - Step 2: `calendar_get_daily_schedule`
   - Step 3: `ai_summarize`
   - Step 4: `notify_user`
2. **Review & Confirmation (`WorkflowDraftCard`):** Nothing runs yet! Satyzen displays the exact steps, schedule, and required integrations so you can inspect them and click **"Confirm & Activate Workflow"**.
3. **Persistence & Scheduling:** FastAPI saves the `Workflow`, `WorkflowStep`s, and `WorkflowSchedule` to PostgreSQL and registers the cron job in `APScheduler`.
4. **Execution (`graph.py` + `engine.py`):** At 8:00 AM (or when you click **Run Now**), `APScheduler` calls `execute_workflow`:
   - Generates a deterministic `idempotency_key` (e.g. `sched:<workflow_id>:2026-12-19T08:00`) so the job never runs twice for the same minute slot.
   - Runs the **LangGraph** state machine step-by-step via `MCPManager.invoke_tool`.
   - If a step requires confirmation (like `gmail_send_email` or `calendar_create_event`), LangGraph pauses, saves an `ApprovalRequest`, and waits until you click **Approve & Execute** in the Activity page.
   - Logs the final summary, step trace, or error message in `execution_records` and delivers your notification in-app.

---

## 5. How MCP Discovers and Executes Tools

- **Discovery:** `MCPManager.discover_tools()` connects using the official `mcp.Client` to both `satyzen-workspace` (in-process MCPServer) and `satyzen-utilities` (a separate Python subprocess communicating over `stdio` JSON-RPC). It calls `await client.list_tools()` to retrieve each tool's name, description, and JSON Schema.
- **Security & Permission Checks:**
  1. `user_id` is **stripped** from schemas shown to the LLM/UI so the AI can never ask to read another user's email.
  2. Every tool invocation is validated against its JSON Schema (`jsonschema.validate`) before execution.
  3. Server code injects the authenticated `user_id` from your JWT session.
  4. Write tools (`gmail_send_email`, `calendar_create_event`) are blocked unless explicit backend human confirmation was granted.
