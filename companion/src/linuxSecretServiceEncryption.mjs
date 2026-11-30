import { createCipheriv, createDecipheriv, randomBytes } from 'node:crypto';
import { execFileSync } from 'node:child_process';

const APP = 'pdftr-siwc-companion';
const ATTRIBUTE_ARGS = ['application', APP, 'purpose', 'credential-encryption'];
const PREFIX = Buffer.from('PTSW1');
const PROVIDER_ID = 'pdftr-secret-service-aes256gcm-v1';
const DEFAULT_TOOL = 'secret-tool';

function lookupRaw({ command, run }) {
  try {
    return String(run(command, ['lookup', ...ATTRIBUTE_ARGS], {
      encoding: 'utf8', timeout: 5000, windowsHide: true,
      stdio: ['ignore', 'pipe', 'pipe'], maxBuffer: 4096,
    }) || '').trim();
  } catch {
    return '';
  }
}
function parseKey(value) {
  if (!/^[A-Za-z0-9+/]{43}=$/.test(value)) {
    throw new Error('Linux keyring encryption key is unavailable or malformed.');
  }
  const key = Buffer.from(value, 'base64');
  if (key.length !== 32 || key.toString('base64') !== value) {
    throw new Error('Linux keyring encryption key is malformed.');
  }
  return key;
}

export function createSecretServiceEncryption({
  command = DEFAULT_TOOL, run = execFileSync,
} = {}) {
  function getKey() {
    return parseKey(lookupRaw({ command, run }));
  }
  return Object.freeze({
    id: PROVIDER_ID,
    async isAvailable() {
      try { getKey(); return true; } catch { return false; }
    },
    async encrypt(plaintext) {
      const key = getKey(), iv = randomBytes(12);
      const cipher = createCipheriv('aes-256-gcm', key, iv);
      const encrypted = Buffer.concat([cipher.update(plaintext, 'utf8'), cipher.final()]);
      return new Uint8Array(Buffer.concat([PREFIX, iv, cipher.getAuthTag(), encrypted]));
    },
    async decrypt(bytes) {
      const buffer = Buffer.from(bytes);
      if (buffer.length < PREFIX.length + 12 + 16 ||
        !buffer.subarray(0, PREFIX.length).equals(PREFIX)) {
        throw new Error('Invalid encrypted credential format.');
      }
      const key = getKey();
      const iv = buffer.subarray(PREFIX.length, PREFIX.length + 12);
      const tag = buffer.subarray(PREFIX.length + 12, PREFIX.length + 28);
      const ciphertext = buffer.subarray(PREFIX.length + 28);
      const decipher = createDecipheriv('aes-256-gcm', key, iv);
      decipher.setAuthTag(tag);
      return Buffer.concat([decipher.update(ciphertext), decipher.final()]).toString('utf8');
    },
  });
}

/** Requires an explicit user action; never rotates an existing key. */
export async function initializeEncryptionKey({
  command = DEFAULT_TOOL, run = execFileSync,
} = {}) {
  const existing = lookupRaw({ command, run });
  if (existing) {
    parseKey(existing);
    return { initialized: false };
  }
  const generated = randomBytes(32).toString('base64');
  try {
    run(command, ['store', '--label', 'PDFTR ChatGPT Companion credential key', ...ATTRIBUTE_ARGS], {
      encoding: 'utf8', timeout: 10000, windowsHide: true,
      input: generated + '\n', stdio: ['pipe', 'pipe', 'pipe'], maxBuffer: 4096,
    });
  } catch {
    throw new Error('Could not save key to the OS Secret Service. Check unlocked keyring and secret-tool.');
  }
  const stored = lookupRaw({ command, run });
  if (stored !== generated) throw new Error('OS keyring did not preserve the encryption key.');
  return { initialized: true };
}
