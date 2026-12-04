"""
Antigravity adapter for YonderX Local Agent.

Verified CLI flags (from actual agy.exe --help):
  --print='<prompt>'           Non-interactive single turn
  --output-format stream-json  NDJSON events: init, step_update, result
  --mode plan|accept-edits|auto
  --model <model-id>
  --add-dir <path>             Workspace directory
  --dangerously-skip-permissions  Auto-approve (Execute mode only)

Mode mapping:
  YonderX plan     → --mode plan
  YonderX approval → --mode accept-edits   (note: in --print mode, edits are
                                             applied without user interaction;
                                             true per-step approval requires PTY)
  YonderX execute  → --mode auto --dangerously-skip-permissions

KNOWN LIMITATION:
  The --print (non-interactive) mode does not support interactive approval dialogs.
  In 'approval' mode via --print, agy applies edits subject to its own permission
  settings (accept-edits mode). True interactive approval is only possible via PTY
  with --prompt-interactive, which is not yet implemented in this adapter.
  This limitation is documented in docs/KNOWN_LIMITATIONS.md.
"""

import subprocess
import json
import os
import logging
from typing import Generator, Tuple

logger = logging.getLogger(__name__)

# agy exit codes — documented from actual observation:
# 0: success
# 1: error (quota, auth, bad args, agent error)
# Any non-zero: treat as failure


class AntigravityAdapter:
    PROVIDER = 'antigravity'

    # Verified from agy.exe --help:
    # --effort  Reasoning effort for the current CLI session (low|medium|high|xhigh|max)
    SUPPORTED_EFFORTS = ['low', 'medium', 'high', 'xhigh', 'max']

    # Map YonderX modes to agy CLI modes
    MODE_MAP = {
        'plan': 'plan',
        'approval': 'accept-edits',
        'execute': 'auto',
    }

    def __init__(self, executable_path: str = ''):
        self.exe = executable_path or self._find_exe()

    @staticmethod
    def _find_exe():
        candidates = [
            r'C:\Users\HP\.gemini\bin\agy.exe',
            os.path.expanduser(r'~\.gemini\bin\agy.exe'),
        ]
        for p in candidates:
            if os.path.isfile(p):
                return p
        return 'agy'

    def validate(self) -> Tuple[bool, str]:
        if not os.path.isfile(self.exe):
            return False, f'Antigravity executable not found: {self.exe}'
        return True, ''

    def describe_invocation(self, prompt: str, mode: str, model: str, working_dir: str, effort: str = None) -> str:
        """Return a sanitised description of the CLI command (no secrets)."""
        agy_mode = self.MODE_MAP.get(mode, 'plan')
        parts = [self.exe, f'--mode {agy_mode}', f'--add-dir {working_dir}',
                 '--output-format stream-json']
        if model:
            parts.append(f'--model {model}')
        if effort:
            parts.append(f'--effort {effort}')
        if mode == 'execute':
            parts.append('--dangerously-skip-permissions')
        parts.append('--print=<prompt>')
        return ' '.join(parts)

    def execute(self, prompt: str, mode: str, model: str, working_dir: str, effort: str = None) -> Generator[dict, None, None]:
        """
        Run the agent and yield event dicts:
          {'type': 'stdout'|'stderr'|'system', 'content': str}
          {'type': 'exit', 'exit_code': int}
        """
        agy_mode = self.MODE_MAP.get(mode, 'plan')
        cmd = [
            self.exe,
            '--mode', agy_mode,
            '--add-dir', working_dir,
            '--output-format', 'stream-json',
        ]
        if model:
            cmd.extend(['--model', model])
        if effort:
            if effort not in self.SUPPORTED_EFFORTS:
                yield {'type': 'stderr', 'content': f'Unsupported effort "{effort}". Supported: {self.SUPPORTED_EFFORTS}'}
                yield {'type': 'exit', 'exit_code': 1}
                return
            cmd.extend(['--effort', effort])
        if mode == 'execute':
            cmd.append('--dangerously-skip-permissions')
        # Attach prompt via --print flag
        cmd.append(f'--print={prompt}')

        logger.info(f'Running agy: mode={agy_mode} model={model} effort={effort} dir={working_dir}')
        yield {'type': 'system', 'content': f'[agy] mode={agy_mode} model={model or "default"} effort={effort or "default"}'}

        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=working_dir,
                text=True,
                encoding='utf-8',
                errors='replace',
            )
        except Exception as e:
            yield {'type': 'stderr', 'content': f'Failed to start agy: {e}'}
            yield {'type': 'exit', 'exit_code': 1}
            return

        # Stream stdout (NDJSON)
        for raw_line in proc.stdout:
            line = raw_line.rstrip('\n')
            if not line:
                continue
            # Try to parse as NDJSON event
            try:
                event = json.loads(line)
                parsed = self._parse_ndjson_event(event)
                if parsed:
                    yield parsed
            except json.JSONDecodeError:
                # Raw text line — emit as stdout
                yield {'type': 'stdout', 'content': line}

        # Capture stderr
        stderr_out = proc.stderr.read()
        if stderr_out:
            for line in stderr_out.splitlines():
                # Filter out AGY_ERROR JSON for structured logging
                if line.startswith('AGY_ERROR:'):
                    try:
                        err_data = json.loads(line[len('AGY_ERROR:'):].strip())
                        yield {'type': 'stderr', 'content': f"[agy error] {err_data.get('short_error', line)}"}
                    except Exception:
                        yield {'type': 'stderr', 'content': line}
                else:
                    yield {'type': 'stderr', 'content': line}

        proc.wait()
        yield {'type': 'system', 'content': f'[agy] exited with code {proc.returncode}'}
        yield {'type': 'exit', 'exit_code': proc.returncode}

    def _parse_ndjson_event(self, event: dict) -> dict | None:
        """Convert an agy NDJSON event to a YonderX log entry."""
        etype = event.get('event', '')

        if etype == 'init':
            cwd = event.get('init', {}).get('cwd', '')
            return {'type': 'system', 'content': f'[agy init] cwd={cwd}'}

        if etype == 'step_update':
            su = event.get('step_update', {})
            state = su.get('state', '')
            step_type = su.get('step_type', '')
            return {'type': 'system', 'content': f'[agy step] {step_type} → {state}'}

        if etype == 'result':
            result = event.get('result', {})
            status = result.get('status', '')
            response = result.get('response', '')
            error = result.get('error', '')
            duration = result.get('duration_seconds', 0)
            tokens = result.get('usage', {}).get('total_tokens', 0)
            msg = f'[agy result] status={status} duration={duration}s tokens={tokens}'
            if error:
                msg += f' error={error}'
            if response:
                return {'type': 'stdout', 'content': response + '\n' + msg}
            return {'type': 'system', 'content': msg}

        # Unknown event type — emit raw
        return {'type': 'system', 'content': f'[agy {etype}] {json.dumps(event)}'}

    def fetch_models(self) -> Tuple[list, str | None]:
        """Fetch models from `agy models`. Returns (models, error_message)."""
        ok, err = self.validate()
        if not ok:
            return [], err
        try:
            result = subprocess.run(
                [self.exe, 'models'],
                capture_output=True, text=True, timeout=20,
                encoding='utf-8', errors='replace',
            )
            models = []
            for line in result.stdout.splitlines():
                parts = line.strip().split('\t')
                if len(parts) >= 2 and parts[0]:
                    models.append({'id': parts[0].strip(), 'name': parts[1].strip()})
                elif len(parts) == 1 and parts[0]:
                    models.append({'id': parts[0].strip(), 'name': parts[0].strip()})
            if models:
                return models, None
            err_msg = (result.stderr or '').strip() or f'agy models returned no models (exit {result.returncode})'
            return [], err_msg
        except subprocess.TimeoutExpired:
            return [], 'Timed out fetching models from agy CLI'
        except Exception as e:
            return [], f'Failed to fetch models: {e}'

    def _run_slash_command(self, slash_cmd: str, timeout: int = 20) -> dict:
        """Execute a CLI slash command via `--output-format stream-json --print=<cmd>`."""
        ok, err = self.validate()
        if not ok:
            return {'ok': False, 'error': err}
        try:
            proc = subprocess.run(
                [self.exe, '--output-format', 'stream-json', f'--print={slash_cmd}'],
                capture_output=True, text=True, timeout=timeout,
                encoding='utf-8', errors='replace',
            )
        except subprocess.TimeoutExpired:
            return {'ok': False, 'error': f'Timed out running {slash_cmd}'}
        except Exception as e:
            return {'ok': False, 'error': f'Failed to run {slash_cmd}: {e}'}

        command_data = None
        result_obj = None
        for raw_line in (proc.stdout or '').splitlines():
            line = raw_line.strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            if ev.get('event') == 'command_result':
                command_data = ev.get('command', {}).get('data')
            elif ev.get('event') == 'result':
                result_obj = ev.get('result', {})
                if command_data is None and 'command' in result_obj:
                    command_data = result_obj.get('command', {}).get('data')

        if result_obj and result_obj.get('status') == 'ERROR':
            return {
                'ok': False,
                'error': result_obj.get('error') or (proc.stderr or '').strip() or f'{slash_cmd} failed',
            }
        if command_data is not None:
            return {'ok': True, 'data': command_data}
        err_text = (proc.stderr or '').strip() or f'No structured output returned for {slash_cmd}'
        return {'ok': False, 'error': err_text}

    def fetch_quota_and_credits(self) -> dict:
        """Retrieve quota pools (/usage) and AI credits (/credits) from the local agy CLI."""
        usage_res = self._run_slash_command('/usage')
        credits_res = self._run_slash_command('/credits')

        groups = None
        retrieval_error = None
        if usage_res.get('ok'):
            groups = usage_res['data'].get('groups', [])
        else:
            retrieval_error = usage_res.get('error', 'Failed to retrieve usage')

        credits_data = credits_res.get('data') if credits_res.get('ok') else None
        credits_error = None if credits_res.get('ok') else credits_res.get('error')

        return {
            'provider': self.PROVIDER,
            'account_identity': None,  # CLI does not expose account email in /usage or /credits
            'groups': groups,
            'credits_data': credits_data,
            'credits_error': credits_error,
            'retrieval_error': retrieval_error,
        }
