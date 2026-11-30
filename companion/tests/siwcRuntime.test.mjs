import test from 'node:test';
import assert from 'node:assert/strict';
import { createLocalChatGPT } from '../src/siwcRuntime.mjs';

test('requires a built official SIWC module and a live OS-backed encryption provider', async () => {
  await assert.rejects(createLocalChatGPT({ sdkModulePath: '/nonexistent/siwc-local.mjs',
    credentialEncryption: { id: 'fake', isAvailable: () => true } }), /SDK|module/i);
  await assert.rejects(createLocalChatGPT({ sdkModulePath: '/nonexistent/siwc-local.mjs',
    credentialEncryption: { id: 'fake', isAvailable: () => false } }), /encryption|keyring/i);
});

test('trusted process can inject a SDK factory with correct OAuth config and no access-token export', async () => {
  let config;
  const provider = { id: 'test-provider', isAvailable: () => true, encrypt: async () => new Uint8Array(),
    decrypt: async () => '' };
  const client = await createLocalChatGPT({
    credentialEncryption: provider, storageDir: '/tmp/pdftr-siwc-test-private',
    createChatGPT(settings) { config = settings; return { getSession: async () => ({ status: 'disconnected' }) }; },
  });
  assert.equal(config.appName, 'PDFTR Companion');
  assert.equal(config.appId, 'pdftr-siwc-companion');
  assert.equal(config.redirectPort, 0);
  assert.equal(config.credentialEncryption, provider);
  assert.equal(typeof client.getSession, 'function');
  assert.equal('accessToken' in client, false);
});
