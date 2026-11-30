#!/usr/bin/env node
import { randomBytes } from 'node:crypto';
import { spawn } from 'node:child_process';
import { mkdtemp, writeFile, rm, chmod } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createSecretServiceEncryption, initializeEncryptionKey } from './linuxSecretServiceEncryption.mjs';
import { createLocalChatGPT } from './siwcRuntime.mjs';
import { createChatCompletionsBridge, createLoopbackServer } from './chatCompletionsBridge.mjs';

const HELP = `PDFTR ChatGPT SIWC Local Companion (no public server or shared OAuth tokens)
Usage:
  node src/cli.mjs help
  node src/cli.mjs init-key
  node src/cli.mjs login
  node src/cli.mjs status
  node src/cli.mjs models
  node src/cli.mjs disconnect
  node src/cli.mjs serve --model MODEL_SLUG [--port 18789] [--max-requests 8]

Requires a user-controlled Linux desktop, unlocked Secret Service keyring,
secret-tool (libsecret-tools), and separately installed official SIWC SDK.
Set PDFTR_SIWC_SDK_MODULE to the SDK's built dist/index.js absolute path.
The official SDK is noncommercial-licensed and is NOT bundled with PDFTR.
No inference is performed by 'login', 'models', or 'status'.
`;

export function parseCliArguments(argv) {
  const [command = 'help', ...args] = argv;
  if (!['help', 'init-key', 'login', 'status', 'models', 'disconnect', 'serve'].includes(command)) {
    throw new Error('Unknown command: ' + command);
  }
  if (command !== 'serve') {
    if (args.length) throw new Error('Unknown arguments to ' + command);
    return { command };
  }
  const options = { command, model: undefined, port: 18789, maxRequests: 8 };
  const seen = new Set();
  for (let i = 0; i < args.length; i += 2) {
    const key = args[i], value = args[i + 1];
    if (seen.has(key)) throw new Error('Duplicate option: ' + key);
    seen.add(key);
    if (key === '--model' && value) options.model = value;
    else if (key === '--port' && value && /^\d{1,5}$/.test(value) &&
      Number(value) >= 1024 && Number(value) <= 65535) options.port = Number(value);
    else if (key === '--max-requests' && value && /^[1-9]\d{0,3}$/.test(value)) {
      options.maxRequests = Number(value);
    } else throw new Error('Unknown or invalid option: ' + key);
  }
  if (!options.model || !/^[a-zA-Z0-9._-]{1,150}$/.test(options.model)) {
    throw new Error('An explicit --model slug is required for serving.');
  }
  return options;
}

export async function createProxySecretFile({ parentDir = process.env.XDG_RUNTIME_DIR || tmpdir() } = {}) {
  const directory = await mkdtemp(join(parentDir, 'pdftr-siwc-'));
  await chmod(directory, 0o700);
  const secretPath = join(directory, 'proxy-secret');
  const secret = randomBytes(32).toString('base64url');
  await writeFile(secretPath, secret + '\n', { flag: 'wx', mode: 0o600 });
  await chmod(secretPath, 0o600);
  return { directory, secretPath, secret };
}

function openDefaultBrowser(url) {
  return new Promise((resolve, reject) => {
    const child = spawn('xdg-open', [url], { detached: true, stdio: 'ignore' });
    child.once('error', () => reject(new Error('Cannot open desktop browser for local SIWC callback.')));
    child.once('spawn', () => { child.unref(); resolve(); });
  });
}

export async function runCli(argv, io = console) {
  const options = parseCliArguments(argv);
  if (options.command === 'help') { io.log(HELP); return; }
  if (options.command === 'init-key') {
    const result = await initializeEncryptionKey();
    io.log(result.initialized
      ? 'OS Secret Service encryption key created. No OAuth credentials stored yet.'
      : 'Existing Secret Service encryption key preserved.');
    return;
  }
  const encryption = createSecretServiceEncryption();
  const client = await createLocalChatGPT({
    sdkModulePath: process.env.PDFTR_SIWC_SDK_MODULE,
    credentialEncryption: encryption,
    openBrowser: openDefaultBrowser,
  });
  if (options.command === 'login') {
    const session = await client.signIn();
    io.log('ChatGPT session status: ' + session.status + '; plan-sharing enabled: ' + session.sharing);
    return;
  }
  if (options.command === 'disconnect') {
    await client.disconnect();
    io.log('Selected ChatGPT profile disconnected.');
    return;
  }
  const session = await client.getSession();
  if (options.command === 'status') {
    io.log(JSON.stringify({ status: session.status, sharing: session.sharing,
      profileLabel: session.profileLabel || null }, null, 2));
    return;
  }
  if (session.status !== 'connected' || session.sharing !== true) {
    throw new Error('Connect ChatGPT and enable plan sharing before listing models or serving.');
  }
  if (options.command === 'models') {
    const models = await client.listModels();
    io.log(JSON.stringify(models, null, 2));
    return;
  }
  const models = await client.listModels();
  if (!models.some(m => m?.slug === options.model)) {
    throw new Error('The requested --model is not available to the selected account.');
  }
  const bridge = createChatCompletionsBridge({
    client, model: options.model, limits: { maxRequests: options.maxRequests },
  });
  const secretFile = await createProxySecretFile();
  let listener;
  try {
    listener = createLoopbackServer({ bridge, proxySecret: secretFile.secret });
    const address = await listener.listen(options.port);
    io.log('Loopback-only OpenAI-compatible endpoint: http://127.0.0.1:' + address.port + '/v1');
    io.log('Model alias: pdftr-siwc');
    io.log('Local API key file (0600; contents are a secret): ' + secretFile.secretPath);
    io.log('Request cap for this process: ' + options.maxRequests + '. No automatic retries.');
    io.log('Only the user-owned local PDFTR process may use this endpoint. Ctrl+C to stop.');
    let shuttingDown = false;
    const shutdown = async () => {
      if (shuttingDown) return;
      shuttingDown = true;
      try { await listener.close(); }
      finally { await rm(secretFile.directory, { recursive: true, force: true }); }
      process.exitCode = 0;
    };
    process.once('SIGINT', shutdown);
    process.once('SIGTERM', shutdown);
  } catch (error) {
    if (listener) await listener.close().catch(() => {});
    await rm(secretFile.directory, { recursive: true, force: true });
    throw error;
  }
}

if (process.argv[1] && fileURLToPath(import.meta.url) === fileURLToPath(new URL('file://' + process.argv[1]))) {
  runCli(process.argv.slice(2)).catch(error => {
    const message = typeof error?.code === 'string' && /^[a-z0-9_-]+$/.test(error.code)
      ? error.code : 'configuration_or_runtime_error';
    console.error('PDFTR SIWC Companion failed (' + message + '). Check prerequisites; no automatic retry.');
    process.exitCode = 1;
  });
}
