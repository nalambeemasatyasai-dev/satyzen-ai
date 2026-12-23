# Satyzen AI

**Your AI. Your Work. Executed.**

Satyzen AI is a full-stack, MCP-powered AI Workflow Execution Assistant built with **FastAPI**, **PostgreSQL**, **MCP Python SDK**, **LangGraph**, **APScheduler**, **Groq API**, and **React 19 (JavaScript) + Vite + Plain CSS3**.

---

## Core Capabilities

- **Intelligent AI Chat:** Real-time SSE streaming via Groq (with swappable `LLMProvider` architecture and dynamic model capability discovery), Markdown & syntax-highlighted code blocks, conversation history (create/rename/delete), copy, regenerate, stop generation, model selection, and file attachments.
- **Natural-Language Workflow Creation & Live Editing:** Convert instructions such as *"Every morning at 8 AM, check my important emails, prepare a summary of my calendar and notify me"* or *"Remind me every 15 minutes"* into structured multi-step workflows, edit schedules via visual Date/Time/Interval controls or chat MCP tools (`workflow_list`, `workflow_update`), and test immediately with **Run Now**.
- **Prompt-Injection Email Firewall:** Scans untrusted incoming Gmail messages for indirect prompt-injection, tool-hijacking, hidden HTML/CSS, and zero-width Unicode obfuscation; quarantines unsafe spans (`[QUARANTINED_...]`), wraps summaries in untrusted-data boundaries, locks external write/send tools automatically on threats, and logs security alerts.
- **Genuine MCP Architecture:** Implements both an authenticated workspace `MCPServer` and a standalone `stdio` JSON-RPC utility `MCPServer`, discovered and invoked via the official `mcp.Client` with JSON Schema validation and backend permission checks.
- **Gmail & Google Calendar Automation:** Google OAuth 2.0 (PKCE) with Fernet-encrypted token storage in PostgreSQL, AI-powered interactive **Gmail Compose** and **Google Calendar Event Composer** popups, conflict checks, and explicit human-in-the-loop approval before sending emails or creating calendar events.
- **Task Scheduling & Live Notifications:** Background `APScheduler` synced with PostgreSQL schedules (runs even when browser is closed), task tracking (`pending`, `in_progress`, `completed`, overdue reminders), idempotency protection against duplicate runs/sends, top-right live alert popups, and optional browser desktop alerts.

---

## Documentation

- [Architecture Guide (Beginner-Friendly)](docs/ARCHITECTURE.md)
- [External Credentials Setup Guide (Groq & Google OAuth)](docs/CREDENTIALS_GUIDE.md)
- [Open-Source Foundation Analysis](docs/FOUNDATION_ANALYSIS.md)

---

## Quick Start (Windows PowerShell)

### 1. Ensure PostgreSQL 17 is Running
If using the local PostgreSQL 17 cluster in `C:\Users\Dell\satyzen-pgsql`:
```powershell
C:\Users\Dell\satyzen-pgsql\pgsql\bin\pg_ctl.exe -D C:\Users\Dell\satyzen-pgsql\data -l C:\Users\Dell\satyzen-pgsql\pg.log start
```

### 2. Configure Backend Environment & Run Migrations
```powershell
cd "e:\Satyzen AI\backend"
Copy-Item .env.example .env   # Skip if already created; add your GROQ_API_KEY
.\.venv\Scripts\alembic.exe upgrade head
```

### 3. Start Backend Server (Port 8000)
```powershell
cd "e:\Satyzen AI\backend"
.\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000 --reload
```
Interactive API docs will be available at: `http://127.0.0.1:8000/docs`

### 4. Start Frontend Dev Server (Port 5173)
Open a second PowerShell terminal:
```powershell
cd "e:\Satyzen AI\frontend"
npm run dev
```
Open `http://localhost:5173` in your browser!

### 5. Run Automated Tests
```powershell
cd "e:\Satyzen AI\backend"
.\.venv\Scripts\pytest.exe -v
```
