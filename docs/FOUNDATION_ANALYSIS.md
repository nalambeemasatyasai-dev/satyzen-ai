# Open-Source Foundation Investigation & Selection

Before writing Satyzen AI, we evaluated open-source personal AI assistant repositories on GitHub (checked December 19, 2026) against our technical, security, licensing, and maintainability requirements.

## Candidates Evaluated

| Candidate | GitHub Repo | Stars / Last Pushed | Primary Stack | License | MCP Support | Decision |
|---|---|---|---|---|---|---|
| **GAIA** | `theexperiencecompany/gaia` | 337 stars / 2026-12-19 | Python (FastAPI, LangGraph, ARQ, Redis, Postgres) + Next.js Nx Monorepo + Electron/Expo/LiveKit | **PolyForm Noncommercial 1.0.0** | Yes (`gaiacpp --mcp`, Python HTTP bridge) | **Not adopted** |
| **OpenDuet** | `CopilotKit/OpenDuet` | 2,254 stars / 2026-12-09 | TypeScript / Bun / Next.js + CopilotKit Runtime + AG-UI + Docker containers | **MIT** | Yes (CopilotKit `mcpServers` SSE/UI renderer) | **Not adopted** |
| **OpenDuet (community)** | `ychampion/openduet` | 17 stars / 2026-10-25 | TypeScript | **Apache-2.0** | Partial | **Not adopted** |
| **Meepo** | `leancoderkavy/meepo` | 7 stars / 2026-02-19 | Rust local daemon + SwiftUI iOS companion | **MIT** | Yes (MCP & A2A in Rust) | **Not adopted** |
| **FastAPI AI MCP** | `Mg30/fastapi-ai-mcp` | 4 stars / 2026-11-01 | Python (FastAPI + Postgres + MCP stdio) | **None declared** | Basic stdio | **Not adopted** |
| **Official MCP Python SDK** | `modelcontextprotocol/python-sdk` | 25,194 stars / 2026-12-18 | Python (`mcp` SDK) | **MIT** | Official Reference SDK | **Adopted (SDK)** |

## Detailed Comparison

1. **GAIA (`theexperiencecompany/gaia`)**
   - **Strengths:** Active repository, Python FastAPI + LangGraph + PostgreSQL architecture, proactive workflows.
   - **Why not selected:** Licensed under **PolyForm Noncommercial 1.0.0**, which forbids commercial product usage. In addition, it is a large Nx monorepo bundling Next.js (instead of React + Vite), Redis/ARQ, Electron, Expo mobile, LiveKit voice agents, and WorkOS/Infisical, adding unnecessary complexity for an independently maintained, beginner-understandable product.

2. **OpenDuet (`CopilotKit/OpenDuet`)**
   - **Strengths:** Clean MIT license, popular active template, human-in-the-loop approval UI patterns, MCP integration.
   - **Why not selected:** Built in TypeScript/Bun/Next.js around CopilotKit's proprietary/hosted Intelligence API and Docker-based computer-use sandboxes rather than Python + FastAPI + SQLAlchemy + Alembic + APScheduler + Groq.

3. **Meepo (`leancoderkavy/meepo`)**
   - **Strengths:** MIT license, privacy-first local daemon design, broad tool coverage.
   - **Why not selected:** Implemented in Rust as a desktop/macOS-centric daemon rather than a Python FastAPI + PostgreSQL + React/Vite SaaS application.

4. **FastAPI AI MCP (`Mg30/fastapi-ai-mcp`)**
   - **Strengths:** Small FastAPI + PostgreSQL + MCP starter.
   - **Why not selected:** Lacks an open-source license (`NOASSERTION`/missing `LICENSE`), minimal activity (4 stars), and lacks workflow planning, LangGraph state machines, APScheduler background execution, OAuth token encryption, or a modern SaaS UI.

## Selected Foundation Strategy

Rather than cloning and renaming an incompatible or non-commercial repository, **Satyzen AI** is built from a clean, modular, independently maintained architecture using battle-tested permissive open-source SDKs:

- **MCP Layer:** Built directly on the official MIT-licensed [`modelcontextprotocol/python-sdk`](https://github.com/modelcontextprotocol/python-sdk) (`mcp`), implementing both a genuine MCP Server (`MCPServer`) and MCP Client (`Client` over `stdio` and in-process/HTTP transports) with backend schema validation and permission checks.
- **LLM Abstraction:** Built around the official Apache-2.0 `groq` Python SDK behind a swappable `LLMProvider` base class.
- **Stateful Workflows:** Uses MIT-licensed `langgraph` for deterministic multi-step workflow execution state graphs paired with APScheduler + PostgreSQL persistence.
- **Frontend:** React + Vite + Tailwind CSS + Lucide icons, taking UX inspiration from ChatGPT, Claude, and Linear.
