import { homedir } from 'node:os';
import { isAbsolute, join } from 'node:path';
import { pathToFileURL } from 'node:url';

/**
 * Thin independently authored interface to OpenAI's optional local DevKit.
 * We DO NOT bundle or redistribute OpenAI's noncommercial-licensed SDK.
 */
export async function createLocalChatGPT({
  sdkModulePath, credentialEncryption, storageDir,
  createChatGPT, openBrowser,
} = {}) {
  if (!credentialEncryption || typeof credentialEncryption.isAvailable !== 'function' ||
    await credentialEncryption.isAvailable() !== true) {
    throw new Error('OS-backed credential encryption is unavailable; unlock the keyring and initialize it first.');
  }
  let factory = createChatGPT;
  if (!factory) {
    if (typeof sdkModulePath !== 'string' || !isAbsolute(sdkModulePath)) {
      throw new Error('An absolute path to the separately installed official SIWC SDK module is required.');
    }
    let sdk;
    try { sdk = await import(pathToFileURL(sdkModulePath).href); }
    catch { throw new Error('Could not import the separately installed official SIWC SDK module.'); }
    factory = sdk.createChatGPT;
  }
  if (typeof factory !== 'function') throw new Error('SIWC SDK is missing createChatGPT.');
  return factory({
    appName: 'PDFTR Companion',
    appId: 'pdftr-siwc-companion',
    redirectPort: 0,
    storageDir: storageDir || join(homedir(), '.config', 'pdftr-siwc-companion'),
    credentialEncryption,
    ...(openBrowser ? { openBrowser } : {}),
  });
}
