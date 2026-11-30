/** Synthetic bridge ONLY for offline integration tests; never authenticates or spends ChatGPT quota. */
import { createChatCompletionsBridge, createLoopbackServer } from '../../src/chatCompletionsBridge.mjs';
const PORT = Number(process.env.PDFTR_TEST_PORT || 18794);
const SECRET = process.env.PDFTR_TEST_SECRET || 'test-local-siwc-bridge-no-auth-20261130';
const calls = [];
function translate(input) {
  const lastUser = input.filter(m => m.role === 'user').at(-1)?.content || '';
  const prefix = '日本語の数式配置検証。';
  const map = text => prefix + text.replace('where ', 'ここで、');
  if (lastUser.includes('## Here is the input:\n\n')) {
    const batch = JSON.parse(lastUser.split('## Here is the input:\n\n').at(-1).trim());
    if (!Array.isArray(batch)) throw new Error('Expected paragraph batch.');
    return JSON.stringify(batch.map(x => ({ id: x.id, output: map(String(x.input || '')) })));
  }
  if (lastUser.includes('Input:\n\n')) return map(lastUser.split('Input:\n\n').at(-1));
  return map(lastUser);
}
const client = {
  async getSession() { return {status:'connected',sharing:true,profileId:'synthetic-integration-only'}; },
  async listModels() { return [{slug:'synthetic-native-test'}]; },
  async streamResponse({input}) { calls.push(input.reduce((n,m)=>n+m.content.length,0));
    return {text:translate(input)}; },
};
const bridge = createChatCompletionsBridge({ client, model:'synthetic-native-test',
  limits: {maxRequests:Number(process.env.PDFTR_TEST_MAX_REQUESTS || 100),maxInputCharsPerRequest:120000,maxTotalInputChars:2500000,maxResponseChars:1000000} });
const server = createLoopbackServer({ bridge, proxySecret:SECRET });
const address = await server.listen(PORT);
console.log('SYNTHETIC_BRIDGE_READY port='+address.port);
const stop = async()=> { console.log('SYNTHETIC_BRIDGE_FINAL_METRICS '+JSON.stringify({
  ...bridge.stats(), inputLengths:calls, maximumInputLength: Math.max(0,...calls),
})); await server.close(); process.exit(0); };
process.once('SIGINT',stop);
process.once('SIGTERM',stop);
