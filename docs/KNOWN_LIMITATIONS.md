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

### Quota / Authentication

The Antigravity CLI uses your existing agy.exe login credentials. If your
account quota is exhausted (e.g., the error `RESOURCE_EXHAUSTED (code 429)`),
execution will fail. YonderX surfaces the error in the execution log.
There is no workaround on the YonderX side — you must wait for your quota to
reset or upgrade your subscription.

---

### Model selection

Models are fetched from `agy.exe models` at agent discovery time. If agy cannot
reach the model list endpoint (quota exhausted, no network), the model list will
be empty. YonderX will still submit the task with the `--model` flag if a model
was selected before the agent went offline; otherwise the default model is used.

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
