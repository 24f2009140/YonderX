# YonderX — Known Limitations

## Antigravity Integration

### Approval Mode (interactive approvals not yet supported)

**What the spec requires:** In Approval mode, the agent should request approval
for each file operation and the user should be able to approve or reject from
the YonderX UI.

**What is currently implemented:** `--mode accept-edits` via `--print` (non-interactive).
In this mode, agy applies edits according to its built-in `accept-edits` policy
without pausing for external input. The YonderX task status is set to
`WAITING_FOR_APPROVAL` on the server when this mode is used (for future use),
but no interactive approval relay is wired up yet.

**Why:** The `agy --print` flag runs a single non-interactive turn. True
per-step approval requires PTY control via `--prompt-interactive (-i)`, which
involves streaming a TTY session, intercepting approval prompts by pattern-matching
stdout, and injecting Y/N responses. This is feasible but was not implemented
in V1 to avoid untested PTY behaviour on Windows.

**What to do manually for now:** Use **Execute** mode (`--mode auto`) when you
want the agent to work autonomously, or **Plan** mode when you only want analysis.
For true interactive approval, the user must run agy directly in a terminal.

**What needs to be built next:** PTY subprocess wrapper using `winpty` or the
Windows ConPTY API, pattern detection for approval prompts in agy stdout, and
a WebSocket channel from the Local Agent to the server to relay approval requests
and responses in real time.

---

### Quota, Credits & Account Identity

YonderX retrieves Antigravity quota pools via `agy.exe --output-format stream-json --print="/usage"` and AI Premium credits via `agy.exe --output-format stream-json --print="/credits"`.

Verified limitations:
- **Account identity:** The `agy.exe` `/usage` and `/credits` JSON responses do not include the signed-in Google account email or user ID. YonderX displays `account_identity` as `null` rather than reading undocumented internal credential files.
- **AI Premium credits:** Accounts without AI Premium credits return `"/credits failed: retrieving credits: no credits info found"`. YonderX surfaces this message directly instead of fabricating a credit balance.
- **5-hour window when weekly limit is exhausted:** When a pool's weekly limit reaches `0%`, `agy` marks the 5-hour bucket `disabled: true`. YonderX hides disabled buckets or marks them `disabled` without fabricating a percentage.
- **Offline devices:** When a device is offline, YonderX marks its last known quota as `STALE (Device Offline)` and disables live refresh until the device reconnects.

---

### Model selection & Reasoning Effort (`--effort`)

Models are fetched from `agy.exe models` and cached locally with a timestamp in `yonderx_agent.json`. If `agy.exe` cannot reach the model endpoint (e.g., network failure), the Local Agent preserves the last cached model list and reports the retrieval error.

Reasoning effort (`--effort`) supports `low`, `medium`, `high`, `xhigh`, and `max` as documented by `agy.exe --help`. Note that `agy.exe models` does not publish per-model effort matrices (some Gemini models encode effort in their model ID, e.g. `gemini-4-hydrogen-high`, while Claude/GPT models do not). YonderX passes `--effort <level>` only when explicitly selected by the user.

---

## Device Management

### Offline task interruption

If a device disconnects mid-execution, the task is left in `RUNNING` state.
YonderX does **not** automatically retry it (spec requirement: never auto-restart
an execution that may still be running). You must manually retry it after
confirming the execution actually stopped.

---

## Database

### SQLite concurrency

SQLite works correctly for single-user development. For multi-user or
high-concurrency deployments, switch to PostgreSQL (see INSTALLATION.md).

---

## Security

- The backend currently runs with `allow_unsafe_werkzeug=True` for development.
  For production, run behind a proper WSGI server (gunicorn + nginx or similar).
- HTTPS is not configured. For LAN or internet deployment, put the backend
  behind a reverse proxy with TLS (nginx + certbot recommended).
- The Local Agent config file (`yonderx_agent.json`) stores the device token in
  plaintext. The token is a SHA-256-hashed secret on the server side. Restrict
  file permissions on the agent config file.
