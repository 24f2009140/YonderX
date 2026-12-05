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

### 5. Start the Local Agent (Background)

```powershell
cd c:\Anirudh\Coding\YonderX\local_agent
python agent.py start
```

Or double-click `YonderX.bat` in the project root to start both the backend and background agent together.

Lifecycle commands:
```powershell
python agent.py start             # Start detached background process (survives terminal close)
python agent.py stop              # Stop background process cleanly
python agent.py restart           # Restart background process
python agent.py status            # Check process PID, server connectivity, roots, and agents
python agent.py install-startup   # Auto-start in user session on Windows login
python agent.py uninstall-startup # Remove from Windows login startup
```

The agent will:
- Run independently of any terminal window (singleton-locked via `yonderx_agent.pid`)
- Send a heartbeat every 15 seconds and automatically reconnect after network/server restarts
- Detect and report Antigravity (`agy.exe`) and its models/efforts
- Retrieve quota pools (`/usage`) and AI credits (`/credits`)
- Poll for tasks every 5 seconds and execute them in your registered workspace roots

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

## Running Automatically on Windows Login

The Local Agent runs in your **logged-in Windows user session** (not Windows Session 0) so interactive agent sessions and local credentials work normally:

```powershell
cd c:\Anirudh\Coding\YonderX\local_agent
python agent.py install-startup
```

This creates `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\YonderXLocalAgent.vbs` (no administrator privileges required) and starts the agent in the background immediately.

---

## Remote Deployment (HTTPS + Reverse Proxy)

The Local Agent connects **outbound-only** to whatever server URL you configure during pairing (`--server https://your-yonderx-domain.com`) or via the `YONDERX_SERVER_URL` environment variable. No inbound port forwarding or public exposure of your computer is required.

Example Nginx reverse proxy config for the central backend:

```nginx
server {
    listen 443 ssl;
    server_name your-yonderx-domain.com;

    location / {
        proxy_pass http://127.0.0.1:5000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    location /socket.io/ {
        proxy_pass http://127.0.0.1:5000/socket.io/;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
    }
}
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
