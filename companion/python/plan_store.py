"""Credential storage ONLY in Linux Secret Service, no plaintext fallback."""
from __future__ import annotations
import json
import os
import subprocess


class PlanStoreError(RuntimeError):
    pass


class KeyringCredentials:
    ATTRS = ('application', 'pdftr-chatgpt-plan-companion', 'purpose', 'oauth-credentials')

    def __init__(self, *, command=None, run=subprocess.run):
        # User-scoped installation can avoid system package changes entirely.
        self.command = command if command is not None else os.environ.get('PDFTR_SECRET_TOOL') or 'secret-tool'
        self.run = run

    def _exec(self, *args, input=None):
        try:
            p = self.run([self.command, *args], input=input, capture_output=True,
                         text=True, timeout=8, check=False)
        except (OSError, subprocess.SubprocessError) as exc:
            raise PlanStoreError('Linux Secret Service keyring unavailable; install and unlock secret-tool.') from exc
        if (p.returncode not in (0, 1) or
            (p.returncode != 0 and args[0] != 'lookup') or
            (p.returncode == 1 and args[0] == 'lookup' and getattr(p, 'stderr', '').strip())):
            raise PlanStoreError('Linux keyring operation failed; no plaintext storage fallback.')
        return p

    def check(self):
        self._exec('lookup', *self.ATTRS)
        return True

    def load(self):
        p = self._exec('lookup', *self.ATTRS)
        if p.returncode == 1 or not p.stdout.strip():
            return None
        try:
            value = json.loads(p.stdout)
        except (ValueError, TypeError) as exc:
            raise PlanStoreError('Invalid credential data in OS keyring.') from exc
        if not isinstance(value, dict):
            raise PlanStoreError('Invalid credential data in OS keyring.')
        return value

    def save(self, data):
        if not isinstance(data, dict) or not data:
            raise PlanStoreError('Invalid credential record.')
        payload = json.dumps(data, separators=(',', ':'), ensure_ascii=False)
        self._exec('store', '--label', 'PDFTR Companion ChatGPT Plan credentials',
                   *self.ATTRS, input=payload)
        if self.load() != data:
            raise PlanStoreError('OS keyring did not confirm encrypted credential persistence.')

    def clear(self):
        self._exec('clear', *self.ATTRS)
        if self.load() is not None:
            raise PlanStoreError('OS keyring refused to erase credentials.')
