# YonderX — Installation & Operations Guide

## Requirements

| Dependency | Version | Notes |
|---|---|---|
| Python | 3.11+ | 3.13.7 tested |
| Node.js | 18+ | Only needed if you want to run the dev server separately |
| Git | Any | For workspace safety checks |
| Antigravity CLI | 1.5.20+ | `C:\Users\<you>\.gemini\bin\agy.exe` |

No Docker. No WSL. Runs natively on Windows.

---

## Quick Start

### 1. Backend

```powershell
cd c:\Anirudh\Coding\YonderX\backend

# First-time: copy and edit environment file
copy .env.example .env
# Edit .env — set SECRET_KEY and JWT_SECRET_KEY to random strings

# Start
python run.py
```

Backend listens on `http://0.0.0.0:5000`.

The SQLite database (`yonderx.db`) is created automatically on first run.

---

### 2. Open the Web App

Open your browser to: **http://localhost:5000**

Create an account, sign in.

---

### 3. Local Agent — Pair a Device

On the computer you want to pair:

```powershell
cd c:\Anirudh\Coding\YonderX\local_agent

# Step 1: Get a pairing code from the web app
#   Devices → Add Device → copy the 8-character code

# Step 2: Run the pairing command
python agent.py pair --code XXXXXXXX --server http://<server-ip>:5000

# Optional: set a device name
python agent.py pair --code XXXXXXXX --server http://192.168.1.10:5000 --name "Home Laptop"
```

The device credentials are saved to `yonderx_agent.json` in the project root.

---

### 4. Register Workspace Roots

After pairing, register the directories where your projects live:

```powershell
python agent.py add-root --path "C:\Anirudh\Coding"
python agent.py add-root --path "D:\Projects"
```

You can also do this from the web app: **Devices → Details → Add Root**.

---

### 5. Start the Local Agent

```powershell
cd c:\Anirudh\Coding\YonderX\local_agent
python agent.py run
```

Or use the convenience script from the project root:
```powershell
.\start_agent.bat
```

The agent will:
- Send a heartbeat every 15 seconds
- Detect and report Antigravity (agy.exe)
- Poll for tasks every 5 seconds
- Execute tasks using the appropriate adapter

---

### 6. Register the Antigravity Agent

After the Local Agent starts:

1. Open the web app → **Agents**
2. You will see "Antigravity" detected
3. Click **Register** to enable it for task submission

---

### 7. Submit a Task

1. **New Task**
2. Select device → Select project (or create new)
3. Enter title + description
4. Select Antigravity agent → select model
5. Choose execution mode: **Plan / Approval / Execute**
6. Submit

---

## Running as a Windows Background Service

To keep the agent running after you close the terminal, use Windows Task Scheduler or NSSM:

### Option A — Task Scheduler

1. Open Task Scheduler
2. Create Basic Task → "YonderX Local Agent"
3. Trigger: At startup
4. Action: Start a program
   - Program: `python`
   - Arguments: `agent.py run`
   - Start in: `C:\Anirudh\Coding\YonderX\local_agent`

### Option B — NSSM (Non-Sucking Service Manager)

```powershell
# Install nssm from https://nssm.cc/download
nssm install YonderXAgent python
nssm set YonderXAgent AppParameters "agent.py run"
nssm set YonderXAgent AppDirectory "C:\Anirudh\Coding\YonderX\local_agent"
nssm start YonderXAgent
```

---

## Diagnostics

```powershell
cd c:\Anirudh\Coding\YonderX\local_agent

# Check connectivity, registered directories, detected agents
python agent.py status
```

---

## Switching to PostgreSQL

Edit `backend/.env`:

```
DATABASE_URL=postgresql://user:password@localhost:5432/yonderx
```

Then run migrations:
```powershell
cd backend
flask db init
flask db migrate -m "initial"
flask db upgrade
```

---

## Stopping

- Backend: `Ctrl+C` in the terminal running `python run.py`
- Agent: `Ctrl+C` in the terminal running `python agent.py run`
- If running as a service: `nssm stop YonderXAgent` or stop via Task Scheduler

Stopping the agent does **not** corrupt execution records. Any RUNNING task will
be left in `RUNNING` state on the server and can be retried manually.
