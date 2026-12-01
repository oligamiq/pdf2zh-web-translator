import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const rootDir = dirname(dirname(fileURLToPath(import.meta.url)));
const defaultPython = join(rootDir, '.venv', 'bin', 'python');
const defaultWorker = join(rootDir, 'python', 'plan_worker.py');
const ACTION_LIMITS_MS = Object.freeze({
  status: 15000, models: 60000, infer: 180000,
  login: 210000, disconnect: 30000, 'check-keyring': 15000,
});
function codedError(code) {
  const safeCode = typeof code === 'string' && /^[a-z0-9_]{1,70}$/.test(code)
    ? code : 'python_worker_unavailable';
  const error = new Error('PDFTR local SIWC worker (' + safeCode + ').');
  error.code = safeCode;
  return error;
}

export function createPythonPlanClient({
  python = process.env.PDFTR_PLAN_PYTHON || (existsSync(defaultPython) ? defaultPython : 'python3'),
  workerPath = defaultWorker, start = spawn,
} = {}) {
  const invoke = (action, payload = {}, { signal } = {}) => new Promise((resolve, reject) => {
    if (signal?.aborted) return reject(codedError('request_aborted'));
    const deadlineMs = ACTION_LIMITS_MS[action];
    if (!deadlineMs) return reject(codedError('unknown_action'));
    let child;
    try {
      // -I discards injected PYTHONPATH/current-directory user modules.
      child = start(python, ['-I', workerPath, action], {
        stdio: ['pipe', 'pipe', 'pipe'], windowsHide: true,
      });
    } catch {
      return reject(codedError('python_worker_unavailable'));
    }
    let settled = false, out = '', terminated = false;
    let forceKillTimer = null;
    const cleanup = () => {
      clearTimeout(timer);
      signal?.removeEventListener('abort', abort);
    };
    const finish = (error, value) => {
      if (settled) return;
      settled = true;
      cleanup();
      if (error) reject(error); else resolve(value);
    };
    const abort = () => {
      if (terminated || settled) return;
      terminated = true;
      // SIGTERM normally interrupts the HTTP transport. If a helper ignores
      // SIGTERM, still prevent unbounded background model usage.
      child.kill('SIGTERM');
      forceKillTimer = setTimeout(() => {
        if (child.exitCode === null && child.signalCode === null) child.kill('SIGKILL');
      }, 450);
      forceKillTimer.unref();
      finish(codedError('request_aborted'));
    };
    const timer = setTimeout(() => {
      terminated = true;
      child.kill('SIGKILL');
      finish(codedError('python_worker_timed_out'));
    }, deadlineMs);
    signal?.addEventListener('abort', abort, { once: true });
    child.on('error', () => finish(codedError('python_worker_unavailable')));
    child.stdout?.on('data', data => {
      out += data.toString('utf8');
      if (out.length > 512_000) {
        terminated = true;
        child.kill('SIGKILL');
        finish(codedError('python_response_too_large'));
      }
    });
    // Provider errors, OAuth codes and environment paths must not appear in user logs.
    child.stderr?.resume();
    child.on('close', code => {
      if (forceKillTimer) clearTimeout(forceKillTimer);
      if (settled || terminated) return;
      let result;
      try { result = JSON.parse(out.trim()); }
      catch { return finish(codedError('python_worker_invalid_response')); }
      if (!result || result.ok !== true) {
        return finish(codedError(result?.error?.code || 'python_worker_unavailable'));
      }
      if (code !== 0) return finish(codedError('python_worker_unavailable'));
      finish(null, result.value);
    });
    try {
      child.stdin?.end(JSON.stringify(payload));
      child.stdin?.on('error', () => {});
    } catch {
      child.kill('SIGKILL');
      finish(codedError('python_worker_unavailable'));
    }
    if (signal?.aborted) abort();
  });
  return Object.freeze({
    checkKeyring: () => invoke('check-keyring'),
    signIn: () => invoke('login'),
    getSession: () => invoke('status'),
    listModels: () => invoke('models'),
    disconnect: () => invoke('disconnect'),
    streamResponse: ({ model, input, instructions, signal }) =>
      invoke('infer', { model, input, instructions }, { signal }),
  });
}
