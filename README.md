# YonderX

**Ideas go further.**

Multi-device AI coding agent orchestration platform.

---

## What it does

Submit a coding task from any device. YonderX routes it to a registered
computer of your choice. That computer's local Antigravity agent executes
it, streams the results back, and you inspect them in the web UI.

The server coordinates. The selected device executes. You stay in control.

---

## Project structure

```
YonderX/
├── backend/              Flask REST API + SocketIO
│   ├── app/
│   │   ├── api/          Blueprints (auth, devices, projects, tasks, agents, notifications)
│   │   ├── core/         Notifications, socket events
│   │   └── models/       SQLAlchemy models
│   ├── config.py
│   ├── run.py
│   └── requirements.txt
├── frontend/             Plain HTML/CSS/JS SPA (no framework)
│   ├── static/
│   │   ├── css/app.css
│   │   └── js/app.js
│   └── templates/index.html
├── local_agent/          Python agent installed on each paired computer
│   ├── adapters/
│   │   └── antigravity.py    agy.exe adapter
│   ├── core/
│   │   ├── client.py     HTTP client to backend
│   │   ├── config.py     Local config (yonderx_agent.json)
│   │   ├── discovery.py  Agent auto-detection
│   │   └── runner.py     Task executor
│   └── agent.py          CLI entrypoint
├── docs/
│   ├── INSTALLATION.md
│   └── KNOWN_LIMITATIONS.md
├── start_backend.bat
└── start_agent.bat
```

---

## Quick start

```powershell
# Backend
cd backend
copy .env.example .env   # edit SECRET_KEY and JWT_SECRET_KEY
python run.py

# Browser: http://localhost:5000
# Create account → Devices → Add Device → copy pairing code

# Local Agent (same or different machine)
cd local_agent
python agent.py pair --code XXXXXXXX --server http://localhost:5000
python agent.py add-root --path "C:\Anirudh\Coding"
python agent.py run
```

See [docs/INSTALLATION.md](docs/INSTALLATION.md) for full instructions.

---

## Supported coding agents

| Provider | Status |
|---|---|
| Antigravity (agy.exe) | Implemented |
| OpenAI Codex | Planned |
| Anthropic Claude Code | Planned |
| Cline | Planned |

---

## Execution modes

| Mode | agy flag | Behaviour |
|---|---|---|
| Plan | `--mode plan` | Analysis only, no code changes |
| Approval | `--mode accept-edits` | Applies edits per built-in policy (interactive approval: see known limitations) |
| Execute | `--mode auto --dangerously-skip-permissions` | Fully autonomous |

---

## Tech stack

- **Backend:** Python 3.13 · Flask 3 · Flask-SQLAlchemy · Flask-JWT-Extended · Flask-SocketIO
- **Frontend:** Vanilla HTML/CSS/JS (no framework)
- **Database:** SQLite (dev) → PostgreSQL (production, single env var change)
- **Local Agent:** Python · subprocess · requests
