"""Automated unit & integration tests for YonderX Google Forms + Gmail Task Dispatch.

All Gmail API calls are mocked; no real coding agents are executed.
"""
import json
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from gmail_dispatch.allowlist import AllowlistError, AllowlistManager
from gmail_dispatch.gmail_client import LABEL_PROCESSED, LABEL_REJECTED, GmailAuthError
from gmail_dispatch.listener import GmailTaskListener
from gmail_dispatch.logger_jsonl import StructuredLogger
from gmail_dispatch.notifier import EmailNotifier, render_status_email
from gmail_dispatch.protocol import ProtocolError, compute_hmac_b64, parse_and_verify_email
from gmail_dispatch.store import LocalTaskStore
from gmail_dispatch.validator import OWNER_ONLY_EXECUTION_POLICY, ValidationError, validate_task_locally

HMAC_SECRET = 'test-hmac-secret-0123456789abcdef'
OWNER_EMAIL = 'owner@example.com'


def _make_signed_email(
    *,
    task_id=None,
    submitted_at=None,
    requester=OWNER_EMAIL,
    protocol='YONDERX_TASK_V1',
    task_overrides=None,
    secret=HMAC_SECRET,
    tamper_sig=False,
    omit_sig=False,
):
    task_obj = {
        'title': 'Fix login validation',
        'description': 'Inspect the login validation logic.',
        'device': 'HOME-PC',
        'project': 'Placement-Portal',
        'agent': 'Antigravity',
        'model': 'gemini-4-hydrogen-medium',
        'effort': 'medium',
        'mode': 'plan',
        'priority': 'high',
    }
    if task_overrides:
        task_obj.update(task_overrides)

    payload_obj = {
        'protocol': protocol,
        'task_id': task_id or str(uuid.uuid4()),
        'submitted_at': submitted_at or datetime.now(timezone.utc).isoformat(),
        'requester': requester,
        'task': task_obj,
    }
    raw_payload = json.dumps(payload_obj)
    sig = 'INVALID_SIG==' if tamper_sig else compute_hmac_b64(raw_payload.encode('utf-8'), secret)
    subject = f"[YONDERX_TASK] {task_obj.get('title', 'Test')}"
    if omit_sig:
        body = f"YONDERX_TASK_V1\nPAYLOAD:\n{raw_payload}\nEND_YONDERX_TASK"
    else:
        body = f"YONDERX_TASK_V1\nPAYLOAD:\n{raw_payload}\nSIGNATURE:\n{sig}\nEND_YONDERX_TASK"
    return subject, body, payload_obj['task_id']


# ── Protocol & HMAC Tests ────────────────────────────────────────────────────

def test_valid_json_and_hmac():
    subj, body, tid = _make_signed_email()
    parsed = parse_and_verify_email(subj, body, HMAC_SECRET)
    assert parsed.task_id == tid
    assert parsed.requester == OWNER_EMAIL
    assert parsed.task['title'] == 'Fix login validation'


def test_invalid_json_rejected():
    bad_payload = '{"protocol": "YONDERX_TASK_V1", broken'
    sig = compute_hmac_b64(bad_payload.encode('utf-8'), HMAC_SECRET)
    body = f"YONDERX_TASK_V1\nPAYLOAD:\n{bad_payload}\nSIGNATURE:\n{sig}\nEND_YONDERX_TASK"
    with pytest.raises(ProtocolError, match='Malformed JSON'):
        parse_and_verify_email('[YONDERX_TASK] Bad', body, HMAC_SECRET)


def test_invalid_hmac_rejected():
    subj, body, _ = _make_signed_email(tamper_sig=True)
    with pytest.raises(ProtocolError, match='Invalid HMAC'):
        parse_and_verify_email(subj, body, HMAC_SECRET)


def test_missing_signature_rejected():
    subj, body, _ = _make_signed_email(omit_sig=True)
    with pytest.raises(ProtocolError, match='Malformed YONDERX_TASK_V1 envelope'):
        parse_and_verify_email(subj, body, HMAC_SECRET)


def test_expired_timestamp_rejected():
    old = (datetime.now(timezone.utc) - timedelta(hours=25)).isoformat()
    subj, body, _ = _make_signed_email(submitted_at=old)
    with pytest.raises(ProtocolError, match='expired'):
        parse_and_verify_email(subj, body, HMAC_SECRET, max_age_seconds=86400)


def test_future_timestamp_rejected():
    future = (datetime.now(timezone.utc) + timedelta(minutes=20)).isoformat()
    subj, body, _ = _make_signed_email(submitted_at=future)
    with pytest.raises(ProtocolError, match='future'):
        parse_and_verify_email(subj, body, HMAC_SECRET, clock_skew_seconds=300)


def test_unknown_protocol_rejected():
    subj, body, _ = _make_signed_email(protocol='YONDERX_TASK_V99')
    with pytest.raises(ProtocolError, match='Unsupported protocol'):
        parse_and_verify_email(subj, body, HMAC_SECRET)


# ── Allowlist & Permission Tests ─────────────────────────────────────────────

def test_allowlist_checks(tmp_path):
    al_path = tmp_path / 'allowlist.json'
    mgr = AllowlistManager(str(al_path))
    mgr.initialize_owner(OWNER_EMAIL)

    # Owner has all permissions
    mgr.check_permission(OWNER_EMAIL, 'submit_tasks')

    # Unauthorized requester rejected
    with pytest.raises(AllowlistError, match='not in the allowlist'):
        mgr.check_permission('attacker@evil.com', 'submit_tasks')

    # Disabled entry rejected
    data = mgr.load()
    data['allowed_senders'].append({
        'email': 'disabled@example.com',
        'label': 'Disabled',
        'reason': 'Test',
        'permissions': ['submit_tasks'],
        'enabled': False,
    })
    # Missing submit_tasks permission rejected
    data['allowed_senders'].append({
        'email': 'notifyonly@example.com',
        'label': 'NotifyOnly',
        'reason': 'Test',
        'permissions': ['receive_notifications'],
        'enabled': True,
    })
    mgr.save(data)

    with pytest.raises(AllowlistError, match='disabled'):
        mgr.check_permission('disabled@example.com', 'submit_tasks')
    with pytest.raises(AllowlistError, match='lacks submit_tasks'):
        mgr.check_permission('notifyonly@example.com', 'submit_tasks')


# ── Local Validation Tests ───────────────────────────────────────────────────

def _local_ctx(tmp_path):
    proj_dir = tmp_path / 'Coding' / 'Placement-Portal'
    proj_dir.mkdir(parents=True, exist_ok=True)
    return {
        'local_device_name': 'HOME-PC',
        'registered_projects': {'Placement-Portal': str(proj_dir)},
        'workspace_roots': [str(tmp_path / 'Coding')],
        'registered_agents': [{
            'provider': 'antigravity',
            'display_name': 'Antigravity',
            'executable_path': 'C:/agy.exe',
            'is_registered': True,
            'supported_models': [{'id': 'gemini-4-hydrogen-medium', 'name': 'Gemini 4 Hydrogen (Medium)'}],
            'supported_efforts': ['low', 'medium', 'high'],
        }],
    }


def test_local_validation_success_and_policy_prepended(tmp_path):
    ctx = _local_ctx(tmp_path)
    subj, body, _ = _make_signed_email()
    parsed = parse_and_verify_email(subj, body, HMAC_SECRET)
    val = validate_task_locally(parsed, **ctx)
    assert val.prompt_with_policy.startswith('YONDERX OWNER-ONLY EXECUTION POLICY:')
    assert val.execution_mode == 'plan'
    assert val.model == 'gemini-4-hydrogen-medium'
    assert val.effort == 'medium'


def test_unregistered_device_project_agent_model_mode_rejected(tmp_path):
    ctx = _local_ctx(tmp_path)

    for overrides, err_pat in [
        ({'device': 'OTHER-PC'}, 'Device mismatch'),
        ({'project': 'Unknown-Repo'}, 'Unregistered project'),
        ({'project': '../outside'}, 'not a filesystem path'),
        ({'agent': 'FakeAgent'}, 'Unregistered or unsupported agent'),
        ({'model': 'invented-model-99'}, 'not available'),
        ({'effort': 'ludicrous'}, 'not supported'),
        ({'mode': 'approval'}, 'not supported'),
        ({'mode': 'turbo'}, 'Unsupported execution mode'),
    ]:
        subj, body, _ = _make_signed_email(task_overrides=overrides)
        parsed = parse_and_verify_email(subj, body, HMAC_SECRET)
        with pytest.raises(ValidationError, match=err_pat):
            validate_task_locally(parsed, **ctx)


# ── SQLite Persistence, Deduplication & Listener Tests ───────────────────────

def _build_listener(tmp_path, mock_gmail=None, store=None, pref='all', execution_enabled=True):
    ctx = _local_ctx(tmp_path)
    slogger = StructuredLogger(str(tmp_path / 'data'))
    store = store or LocalTaskStore(str(tmp_path / 'data' / 'yonderx.db'))
    allowlist = AllowlistManager(str(tmp_path / 'data' / 'allowlist.json'))
    allowlist.initialize_owner(OWNER_EMAIL)

    gmail = mock_gmail or MagicMock()
    notifier = EmailNotifier(gmail, allowlist, store, slogger, preference=pref, max_retries=0)
    runner = MagicMock()
    runner.config = MagicMock()

    listener = GmailTaskListener(
        gmail_client=gmail,
        store=store,
        allowlist=allowlist,
        notifier=notifier,
        structured_logger=slogger,
        task_runner=runner,
        hmac_secret=HMAC_SECRET,
        local_device_name=ctx['local_device_name'],
        registered_projects=ctx['registered_projects'],
        workspace_roots=ctx['workspace_roots'],
        get_registered_agents=lambda: ctx['registered_agents'],
        poll_interval=30,
        execution_enabled=execution_enabled,
    )
    return listener, store, gmail, slogger


def test_sqlite_persistence_dedup_and_restart_recovery(tmp_path):
    listener, store, gmail, _ = _build_listener(tmp_path)
    subj, body, tid = _make_signed_email()

    listener.process_message({'id': 'gm-1', 'subject': subj, 'body': body})
    # Message labelled processed after persistence
    gmail.apply_label.assert_called_with('gm-1', LABEL_PROCESSED)
    assert store.get_task(tid)['status'] == 'PENDING'

    # Duplicate Gmail message ID skipped
    gmail.reset_mock()
    listener.process_message({'id': 'gm-1', 'subject': subj, 'body': body})
    gmail.apply_label.assert_not_called()

    # Duplicate task_id under a different Gmail message ID is labelled processed & not duplicated
    listener.process_message({'id': 'gm-2', 'subject': subj, 'body': body})
    gmail.apply_label.assert_called_with('gm-2', LABEL_PROCESSED)
    assert len(store.get_pending_tasks()) == 1

    # Restart recovery: reopening SQLite sees the persisted PENDING task
    reopened = LocalTaskStore(str(tmp_path / 'data' / 'yonderx.db'))
    pending = reopened.get_pending_tasks()
    assert len(pending) == 1 and pending[0]['task_id'] == tid


def test_message_remains_pending_if_db_persistence_fails(tmp_path):
    listener, store, gmail, _ = _build_listener(tmp_path)
    store.enqueue_task = MagicMock(side_effect=RuntimeError('disk full'))
    subj, body, _ = _make_signed_email()

    listener.process_message({'id': 'gm-fail-db', 'subject': subj, 'body': body})
    # Must NOT label as processed or rejected when DB fails
    gmail.apply_label.assert_not_called()


def test_rejected_request_logged_safely_without_secrets(tmp_path):
    listener, _, gmail, _ = _build_listener(tmp_path)
    subj, body, _ = _make_signed_email(tamper_sig=True)

    listener.process_message({'id': 'gm-bad', 'subject': subj, 'body': body})
    gmail.apply_label.assert_called_with('gm-bad', LABEL_REJECTED)

    rej_file = tmp_path / 'data' / 'logs' / 'rejected' / 'rejected-requests.jsonl'
    content = rej_file.read_text(encoding='utf-8')
    assert 'Invalid HMAC' in content
    assert HMAC_SECRET not in content


def test_gmail_network_and_auth_failure_handled_gracefully(tmp_path):
    import threading
    gmail = MagicMock()
    gmail.fetch_pending_task_messages.side_effect = [
        ConnectionError('network down'),
        GmailAuthError('token expired'),
    ]
    listener, _, _, _ = _build_listener(tmp_path, mock_gmail=gmail)

    stop = threading.Event()
    # Stop immediately after 2 loop iterations by hooking slogger
    calls = {'n': 0}
    orig_log = listener.slogger.log_event

    def _count_and_stop(ev, **kw):
        orig_log(ev, **kw)
        calls['n'] += 1
        if calls['n'] >= 2:
            stop.set()

    listener.slogger.log_event = _count_and_stop
    # Run with tiny wait so test finishes instantly
    stop_wait_orig = stop.wait
    stop.wait = lambda _t: stop.is_set()
    listener.run_loop(stop)
    assert calls['n'] == 2


# ── HTML Escaping, Deduplication & Notification Tests ────────────────────────

def test_html_escaping_and_plain_text_generation():
    task = {
        'task_id': '1234',
        'title': '<script>alert(1)</script>',
        'submitted_at': '2026-12-12T00:00:00Z',
        'device': 'HOME-PC',
        'project': 'Proj<img src=x onerror=alert(1)>',
        'agent': 'Antigravity',
        'model': 'gemini-4-hydrogen-medium',
        'effort': 'medium',
        'execution_mode': 'plan',
    }
    subj, plain, html_body = render_status_email('TASK_COMPLETED', task=task, summary_text='<b>Done</b>')
    assert '<script>' not in html_body
    assert '&lt;script&gt;alert(1)&lt;/script&gt;' in html_body
    assert '&lt;b&gt;Done&lt;/b&gt;' in html_body
    assert 'YonderX Task Status: COMPLETED' in plain


def test_notification_permissions_dedup_and_failure_isolation(tmp_path):
    listener, store, gmail, _ = _build_listener(tmp_path, pref='all')
    subj, body, tid = _make_signed_email()
    listener.process_message({'id': 'gm-notif', 'subject': subj, 'body': body})
    task = store.get_task(tid)

    # First TASK_RECEIVED sent during process_message; duplicate must be suppressed
    sent_count_1 = gmail.send_email.call_count
    assert sent_count_1 == 1
    assert listener.notifier.notify('TASK_RECEIVED', task=task) is False
    assert gmail.send_email.call_count == 1

    # Notification failure must not raise or interrupt execution
    gmail.send_email.side_effect = RuntimeError('Gmail API 503')
    assert listener.notifier.notify('TASK_COMPLETED', task=task, execution={'exit_code': 0}) is False

    # Missing receive_execution_results permission suppresses completion email
    al = listener.allowlist
    data = al.load()
    data['allowed_senders'][0]['permissions'] = ['submit_tasks']  # remove notification perms
    al.save(data)
    gmail.send_email.side_effect = None
    gmail.send_email.reset_mock()
    assert listener.notifier.notify('TASK_FAILED', task=task, error_summary='err') is False
    gmail.send_email.assert_not_called()


# ── Queue-Only Mode & Explicit Registration Tests ────────────────────────────

def test_queue_only_mode_never_executes_even_after_restart(tmp_path, monkeypatch):
    import threading
    import core.runner as runner_mod

    run_calls = []
    monkeypatch.setattr(runner_mod.TaskRunner, 'run_task', lambda self, task: run_calls.append(task))

    # Default execution_enabled=False
    listener, store, gmail, _ = _build_listener(tmp_path, pref='all', execution_enabled=False)
    assert listener.execution_enabled is False

    subj, body, tid = _make_signed_email()
    listener.process_message({'id': 'gm-q1', 'subject': subj, 'body': body})

    # Persisted as QUEUED, labelled processed, receipt email sent, TaskRunner NEVER called
    assert store.get_task(tid)['status'] == 'QUEUED'
    gmail.apply_label.assert_called_with('gm-q1', LABEL_PROCESSED)
    assert gmail.send_email.call_count == 1
    assert 'QUEUED' in gmail.send_email.call_args[0][1]

    listener.dispatch_pending_tasks()
    assert run_calls == []

    # Simulate Local Agent restart with execution_enabled still False
    reopened_store = LocalTaskStore(str(tmp_path / 'data' / 'yonderx.db'))
    listener2, _, _, _ = _build_listener(tmp_path, mock_gmail=gmail, store=reopened_store, execution_enabled=False)
    stop = threading.Event()
    stop.set()
    listener2.run_loop(stop)
    assert reopened_store.get_task(tid)['status'] == 'QUEUED'
    assert run_calls == []


def test_enabling_execution_dispatches_queued_tasks_exactly_once(tmp_path, monkeypatch):
    import time
    import core.runner as runner_mod

    run_calls = []
    monkeypatch.setattr(runner_mod.TaskRunner, 'run_task', lambda self, task: run_calls.append(task['id']))

    # 1. Enqueue in queue-only mode
    listener_q, store, gmail, _ = _build_listener(tmp_path, execution_enabled=False)
    subj, body, tid = _make_signed_email()
    listener_q.process_message({'id': 'gm-q2', 'subject': subj, 'body': body})
    assert store.get_task(tid)['status'] == 'QUEUED'
    assert run_calls == []

    # 2. Restart with execution_enabled=True -> promotes QUEUED to PENDING and dispatches once
    listener_exec, _, _, _ = _build_listener(tmp_path, mock_gmail=gmail, store=store, execution_enabled=True)
    listener_exec.dispatch_pending_tasks()
    listener_exec.dispatch_pending_tasks()  # calling twice must NOT dispatch twice
    time.sleep(0.2)
    assert run_calls == [tid]


def test_discovered_agent_not_automatically_registered(tmp_path):
    ctx = _local_ctx(tmp_path)
    ctx['registered_agents'][0]['is_registered'] = False  # discovered on disk, NOT explicitly registered
    subj, body, _ = _make_signed_email()
    parsed = parse_and_verify_email(subj, body, HMAC_SECRET)
    with pytest.raises(ValidationError, match='Unregistered or unsupported agent'):
        validate_task_locally(parsed, **ctx)
