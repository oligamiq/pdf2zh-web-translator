import { createHash } from 'node:crypto';

/**
 * Pre-integration safe defaults are bounds on character counts and request counts,
 * NOT ChatGPT token/credit estimates or a promise about subscription usage.
 */
export const DEFAULT_LIMITS = Object.freeze({
  maxRequestsPerJob: 8,
  maxSourceCharsPerJob: 30_000,
  maxGroupChars: 4_000,
  maxParagraphsPerGroup: 8,
});

const INSTRUCTION_VERSION = 'pdftr-siwc-en-ja-20261130-v1';
const BASE_INSTRUCTIONS = [
  'Translate the supplied JSON paragraphs from English to natural, standard Japanese.',
  'Write Japanese scientific and engineering terminology; do not introduce Simplified Chinese terms.',
  'Preserve every paragraph id, mathematical expression, markup and placeholder exactly.',
  'Return ONLY valid JSON: {"paragraphs":[{"id":"...","text":"..."}]}.',
  'Keep the input order, with exactly one output paragraph per input paragraph.',
].join('\n');
const PLACEHOLDER_PATTERN = /__(?:MATH|FORMULA|IMAGE)_[A-Za-z0-9_-]+__/g;

function limitsOrThrow(limits) {
  const result = { ...DEFAULT_LIMITS, ...limits };
  for (const [name, value] of Object.entries(result)) {
    if (!Number.isSafeInteger(value) || value < 1) throw new Error('Invalid safety limit: ' + name);
  }
  return result;
}

export function planGroups(paragraphs, limits = DEFAULT_LIMITS) {
  const caps = limitsOrThrow(limits);
  if (!Array.isArray(paragraphs)) throw new Error('Paragraphs must be an array.');
  const groups = [];
  const ids = new Set();
  let group = [], groupChars = 0, totalChars = 0;
  for (const paragraph of paragraphs) {
    if (!paragraph || typeof paragraph.id !== 'string' || !paragraph.id.trim() ||
      typeof paragraph.text !== 'string' || !paragraph.text.trim()) {
      throw new Error('Every paragraph requires a nonempty id and text.');
    }
    if (ids.has(paragraph.id)) throw new Error('Duplicate paragraph id: ' + paragraph.id);
    ids.add(paragraph.id);
    const n = paragraph.text.length;
    if (n > caps.maxGroupChars) throw new Error('A paragraph exceeds the group character limit.');
    totalChars += n;
    if (totalChars > caps.maxSourceCharsPerJob) throw new Error('Source character limit exceeded.');
    if (group.length && (group.length === caps.maxParagraphsPerGroup ||
      groupChars + n > caps.maxGroupChars)) {
      groups.push(group);
      group = [];
      groupChars = 0;
    }
    group.push({ id: paragraph.id, text: paragraph.text });
    groupChars += n;
  }
  if (group.length) groups.push(group);
  if (groups.length > caps.maxRequestsPerJob) {
    throw new Error('Request limit exceeded before translation starts.');
  }
  return groups;
}

function placeholders(text) {
  return (text.match(PLACEHOLDER_PATTERN) || []).sort();
}

function validateOutput(raw, group) {
  if (typeof raw !== 'string' || !raw.trim()) throw new Error('Empty or incomplete response.');
  let parsed;
  try { parsed = JSON.parse(raw); } catch { throw new Error('Response is not valid JSON.'); }
  if (!parsed || !Array.isArray(parsed.paragraphs) || parsed.paragraphs.length !== group.length) {
    throw new Error('Response paragraph count mismatch.');
  }
  return group.map((source, index) => {
    const translated = parsed.paragraphs[index];
    if (!translated || translated.id !== source.id ||
      typeof translated.text !== 'string' || !translated.text.trim()) {
      throw new Error('Response paragraph ID or text mismatch.');
    }
    if (JSON.stringify(placeholders(source.text)) !==
      JSON.stringify(placeholders(translated.text))) {
      throw new Error('Translation changed math/image placeholders.');
    }
    return { id: source.id, text: translated.text };
  });
}

function cacheKey({ accountNamespace, model, glossaryVersion, glossaryEntries, group }) {
  return createHash('sha256').update(JSON.stringify({
    accountNamespace, model, glossaryVersion, glossaryEntries,
    instructionVersion: INSTRUCTION_VERSION, group,
  })).digest('hex');
}

/**
 * Receives an authorized local SIWC-compatible client injected by the user-owned app.
 * Does not perform OAuth, store tokens, make direct network calls or use PDFTR Worker.
 */
export async function translateParagraphs({
  client, accountNamespace, model, paragraphs, glossaryEntries = [],
  glossaryVersion = 'none', cache = new Map(), limits = DEFAULT_LIMITS,
}) {
  if (typeof accountNamespace !== 'string' || !accountNamespace.trim()) {
    throw new Error('An account-specific cache namespace is required.');
  }
  if (typeof model !== 'string' || !model.trim()) throw new Error('A model slug is required.');
  if (!client || typeof client.getSession !== 'function' ||
    typeof client.listModels !== 'function' || typeof client.streamResponse !== 'function') {
    throw new Error('An authorized SIWC client is required.');
  }
  if (!(cache instanceof Map)) throw new Error('Cache must be a local Map.');
  if (!Array.isArray(glossaryEntries) || glossaryEntries.some(e =>
    !e || typeof e.source !== 'string' || typeof e.target !== 'string')) {
    throw new Error('Glossary entries must have string source and target fields.');
  }
  const groups = planGroups(paragraphs, limits); // fail before spending quota
  const session = await client.getSession();
  if (session?.sharing !== true) throw new Error('ChatGPT plan usage permission not granted.');
  const availableModels = await client.listModels();
  if (!Array.isArray(availableModels) || !availableModels.some(m => m?.slug === model)) {
    throw new Error('Model is not available to the signed-in ChatGPT account.');
  }
  const glossary = glossaryEntries.length ? '\nReviewed terminology: ' +
    JSON.stringify(glossaryEntries) : '';
  const instructions = BASE_INSTRUCTIONS + glossary;
  const output = [];
  let requestsMade = 0, cacheHits = 0;
  for (const group of groups) {
    const key = cacheKey({ accountNamespace, model, glossaryVersion, glossaryEntries, group });
    let translated = cache.get(key);
    if (translated) {
      cacheHits++;
    } else {
      requestsMade++; // a failed attempt also consumed this local reservation
      const response = await client.streamResponse({
        model,
        input: JSON.stringify({ sourceLanguage: 'English', targetLanguage: 'Japanese', paragraphs: group }),
        instructions,
      });
      translated = validateOutput(response?.text, group); // SDK resolves only after response.completed
      cache.set(key, translated); // never cache partial or invalid output
    }
    output.push(...translated);
  }
  return {
    paragraphs: output,
    requestsMade,
    cacheHits,
    requestCap: limitsOrThrow(limits).maxRequestsPerJob,
  };
}
