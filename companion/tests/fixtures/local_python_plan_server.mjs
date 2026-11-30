/** Synthetic plan-worker client + genuine Node HTTP bridge; offline PDFTR native acceptance only. */
import { createPythonPlanClient } from '../../src/pythonPlanClient.mjs';
import { createChatCompletionsBridge, createLoopbackServer } from '../../src/chatCompletionsBridge.mjs';
import { fileURLToPath } from 'node:url';
import { join, dirname } from 'node:path';
const pythonWorker = join(dirname(fileURLToPath(import.meta.url)), 'fake_plan_worker.py');
const client = createPythonPlanClient({python:'python3',workerPath:pythonWorker});
const bridge = createChatCompletionsBridge({client,model:'synthetic-native-test',
  limits:{maxRequests:8,maxInputCharsPerRequest:4000,maxTotalInputChars:30000,maxResponseChars:64000}});
const server=createLoopbackServer({bridge,proxySecret:process.env.PDFTR_TEST_SECRET || 'test-local-siwc-bridge-no-auth-20261130'});
const info=await server.listen(Number(process.env.PDFTR_TEST_PORT||18794));
console.log('SYNTHETIC_PYTHON_PLAN_READY port='+info.port);
const shutdown=async()=>{
  console.log('SYNTHETIC_PYTHON_PLAN_METRICS '+JSON.stringify(bridge.stats()));
  await server.close();
  process.exit(0);
};
process.once('SIGINT',shutdown);
process.once('SIGTERM',shutdown);
