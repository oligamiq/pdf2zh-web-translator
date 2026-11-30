import test from 'node:test';
import assert from 'node:assert/strict';
import { createSecretServiceEncryption, initializeEncryptionKey } from '../src/linuxSecretServiceEncryption.mjs';

function fakeSecretTool() {
  let key;
  const calls = [];
  return { calls, run(command, args, options = {}) {
    calls.push({ command, args });
    if (command !== 'secret-tool') throw new Error('not supported');
    if (args[0] === 'lookup') {
      if (!key) throw new Error('no such secret');
      return key + '\n';
    }
    if (args[0] === 'store') {
      key = String(options.input).trim();
      return '';
    }
    throw new Error('unexpected operation');
  } };
}

test('requires explicit key initialization and fails closed when unavailable', async () => {
  const s = fakeSecretTool();
  const provider = createSecretServiceEncryption({ run: s.run });
  assert.equal(await provider.isAvailable(), false);
  await assert.rejects(provider.encrypt('secret'), /keyring|key|unavailable/i);
  assert.equal(s.calls.some(x => x.args[0] === 'store'), false);
});

test('encryption key persists only in OS keyring abstraction; AEAD rejects tampering', async () => {
  const s = fakeSecretTool();
  await initializeEncryptionKey({ run: s.run });
  const provider = createSecretServiceEncryption({ run: s.run });
  assert.equal(await provider.isAvailable(), true);
  const one = await provider.encrypt('secret-token-data');
  const two = await provider.encrypt('secret-token-data');
  assert.equal(typeof one, 'object');
  assert.ok(one instanceof Uint8Array);
  assert.notDeepEqual(one, two);
  assert.equal(await provider.decrypt(one), 'secret-token-data');
  assert.equal(await provider.decrypt(two), 'secret-token-data');
  one[one.length - 1] ^= 1;
  await assert.rejects(provider.decrypt(one));
  assert.equal(s.calls.some(x => x.args[0] === 'store'), true);
  assert.ok(s.calls.every(x => !JSON.stringify(x).includes('secret-token-data')));
});

test('explicit repeated setup does not rotate existing key', async () => {
  const s = fakeSecretTool();
  await initializeEncryptionKey({ run: s.run });
  const provider = createSecretServiceEncryption({ run: s.run });
  const ciphertext = await provider.encrypt('existing-data');
  await initializeEncryptionKey({ run: s.run });
  assert.equal(await provider.decrypt(ciphertext), 'existing-data');
  assert.equal(s.calls.filter(x => x.args[0] === 'store').length, 1);
});

test('malformed key or encryption payload is rejected', async () => {
  const s = { run(_cmd, args) { if (args[0] === 'lookup') return 'invalid\n'; throw Error('bad'); } };
  const provider = createSecretServiceEncryption({ run: s.run });
  assert.equal(await provider.isAvailable(), false);
  await assert.rejects(provider.encrypt('sensitive'));
});

test('credential encryption supports Unicode without plaintext fallbacks', async () => {
  const s = fakeSecretTool();
  await initializeEncryptionKey({ run: s.run });
  const provider = createSecretServiceEncryption({ run: s.run });
  const encrypted = await provider.encrypt('認証情報—チェック');
  assert.equal(await provider.decrypt(encrypted), '認証情報—チェック');
  assert.equal(Buffer.from(encrypted).includes(Buffer.from('認証情報')), false);
});
