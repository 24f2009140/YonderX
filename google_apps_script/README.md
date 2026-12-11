# YonderX Google Form + Apps Script Setup

## 1. Create the Private Google Form

Create a Google Form restricted to yourself (Settings → Responses → **Collect email addresses: Verified**, **Limit to 1 response** optional, **Restrict to your account / do not share publicly**).

Add these exact questions (titles must match `Code.gs`):

| Question Title | Type | Required | Notes |
|---|---|---|---|
| `Task Title` | Short answer | Yes | Short summary |
| `Task Description` | Paragraph | Yes | Detailed instructions |
| `Device` | Short answer or Dropdown | Yes | Must match your local device name (e.g. `HOME-PC`) |
| `Project` | Short answer or Dropdown | Yes | Must match a registered project name (e.g. `YonderX`) |
| `Agent` | Dropdown | Yes | `Antigravity` |
| `Model` | Short answer or Dropdown | No | e.g. `gemini-4-hydrogen-medium` |
| `Reasoning Effort` | Dropdown | No | `low`, `medium`, `high` |
| `Execution Mode` | Dropdown | Yes | `plan`, `execute` |
| `Priority` | Dropdown | No | `low`, `normal`, `high`, `urgent` |

---

## 2. Install Apps Script

1. In the Google Form, click **⋮ (More)** → **Script editor**.
2. Replace the contents of `Code.gs` with [Code.gs](Code.gs).
3. Save the project (`Ctrl+S`).

---

## 3. Configure Script Properties

In Apps Script → **Project Settings** (gear icon) → **Script Properties** → **Add script property**:

| Property | Value |
|---|---|
| `YONDERX_OWNER_EMAIL` | Your verified Google email address |
| `YONDERX_INBOX_EMAIL` | Dedicated YonderX Gmail address polled by the Local Agent |
| `YONDERX_HMAC_SECRET` | The 64-char hex secret printed by `python agent.py gmail-setup` |

---

## 4. Install the Form-Submit Trigger

1. In Apps Script, click **Triggers** (clock icon on left).
2. Click **+ Add Trigger**.
3. Configure:
   - Function: `onFormSubmit`
   - Deployment: `Head`
   - Event source: `From form`
   - Event type: `On form submit`
4. Click **Save** and complete the Google authorization prompt for your account.
