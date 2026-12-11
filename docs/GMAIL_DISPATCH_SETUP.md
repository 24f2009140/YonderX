# YonderX — Google Forms + Gmail Task Dispatch Setup

## Architecture

- **Remote submission:** Private Google Form → Google Apps Script (`Code.gs`) signs the JSON payload with HMAC-SHA256 and emails it to your dedicated YonderX Gmail inbox.
- **Local execution:** Windows Local Agent (`local_agent/agent.py`) polls Gmail API via OAuth 2.0 every 30s (configurable), verifies HMAC + allowlist + local project/agent/model/effort, persists to `data/yonderx.db`, runs `TaskRunner` + `AntigravityAdapter`, logs to `data/logs/`, and emails HTML + plain-text status updates back to the verified requester.
- **No public backend, no Vercel, no Supabase, no inbound ports.**

---

## 1. Gmail API & OAuth 2.0 Setup (Manual Google Cloud Steps)

1. Go to [Google Cloud Console](https://console.cloud.google.com/) and create/select a project.
2. Enable the **Gmail API** (**APIs & Services → Library → Gmail API → Enable**).
3. Configure **OAuth consent screen** (**External** or **Internal**, add your YonderX Gmail account as a Test User if in Testing mode).
4. Create **Credentials → Create Credentials → OAuth client ID → Desktop app**.
5. Download the client JSON and save it to:
   ```
   c:\Anirudh\Coding\YonderX\data\gmail_credentials.json
   ```

---

## 2. Local Agent Configuration

```powershell
cd c:\Anirudh\Coding\YonderX\local_agent
pip install -r requirements.txt

# 1. Initialize allowlist, device name, projects, and generate HMAC secret
python agent.py gmail-setup --owner "you@gmail.com" --device "HOME-PC" --project "YonderX=C:\Anirudh\Coding\YonderX"

# 2. Authorize Gmail OAuth 2.0 (opens browser for Google sign-in)
python agent.py gmail-auth

# 3. Start Local Agent in background (or install login startup)
python agent.py start
python agent.py install-startup   # optional: auto-start on Windows login
```

Register additional projects anytime:
```powershell
python agent.py add-project --name "MyProject" --path "C:\Anirudh\Coding\MyProject"
```

---

## 3. Google Form + Apps Script Setup

Follow [google_apps_script/README.md](../google_apps_script/README.md) to:
1. Create your private Google Form with **Collect email addresses: Verified**.
2. Paste [google_apps_script/Code.gs](../google_apps_script/Code.gs).
3. Set Script Properties (`YONDERX_OWNER_EMAIL`, `YONDERX_INBOX_EMAIL`, `YONDERX_HMAC_SECRET`).
4. Install the `On form submit` trigger.

---

## 4. Allowlist & Notification Preferences

- **Allowlist:** `c:\Anirudh\Coding\YonderX\data\allowlist.json`
  - Only the owner is authorized by default (`submit_tasks`, `receive_notifications`, `receive_execution_results`).
  - Edit this file locally to disable/enable senders, adjust permission scopes, or set `expires_at`.
- **Notification preference:** In `local_agent/yonderx_agent.json` under `gmail_dispatch.notification_preference`:
  - `"important_only"` (default): sends `TASK_WAITING_FOR_APPROVAL`, `TASK_COMPLETED`, `TASK_FAILED`, `TASK_REJECTED`.
  - `"all"`: also sends `TASK_RECEIVED`, `TASK_QUEUED`, `TASK_STARTED`.

---

## 5. Manual End-to-End Test Procedure

1. Run `python agent.py start` and confirm `python agent.py status` shows `RUNNING`.
2. Open your private Google Form and submit a test task (`Mode: plan`, `Device: HOME-PC`, `Project: YonderX`, `Agent: Antigravity`, `Model: gemini-4-hydrogen-low`, `Effort: low`).
3. Verify `[YONDERX_TASK] ...` arrives in your YonderX Gmail inbox.
4. Within 30 seconds, verify the Local Agent labels the email `YONDERX_PROCESSED`, records the task in `data/yonderx.db`, writes `data/logs/executions/<TASK_UUID>.log`, and sends you an HTML `COMPLETED` email.
