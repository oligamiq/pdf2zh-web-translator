export const GEMINI_PROXY_BASE_URL = 'https://pdftr.oligami.workers.dev/internal/gemini/v1';

/** Stable routing policy only for the protected PDFTR-to-Gemini gateway relay. */
/** Fail closed before queuing a job if the internal gateway cannot be authenticated. */
export function publicFallbackRouteReady(
  baseUrl: string | undefined,
  env: { PDFTR_GEMINI_PROXY_TOKEN?: string; GEMINI_GATEWAY_BEARER?: string; GEMINI_GATEWAY?: unknown },
): boolean {
  if(baseUrl?.replace(/\/+$/, '') !== GEMINI_PROXY_BASE_URL)return true;
  return !!(env.PDFTR_GEMINI_PROXY_TOKEN && env.GEMINI_GATEWAY_BEARER && env.GEMINI_GATEWAY);
}

export function publicFallbackProviderTuning(baseUrl: string | undefined): {
  timeoutSeconds: number | null;
  reasoningEffort: 'low' | null;
} {
  return baseUrl?.replace(/\/+$/, '') === GEMINI_PROXY_BASE_URL
    ? { timeoutSeconds: 120, reasoningEffort: 'low' }
    : { timeoutSeconds: null, reasoningEffort: null };
}

export type PublicFallbackConfigError =
  | "missing_source"
  | "missing_endpoint_or_model"
  | "missing_api_key";

export type PublicFallbackProviderSpec = {
  displayName: string;
  providerType: string;
  baseUrl: string;
  model: string;
  priority: number;
  usesServerApiKey: boolean;
  serverApiKeyIndex: number | null;
};

export function publicFallbackConfigError(
  source: string | undefined,
  baseUrl: string | undefined,
  model: string | undefined,
  hasApiKey: boolean,
): PublicFallbackConfigError | null {
  if (!source) return "missing_source";
  if (source === "siliconflow_free") return null;
  if (!baseUrl || !model) return "missing_endpoint_or_model";
  if ((source === "openaicompatible" || source === "openai_compatible" || source === "gemini") && !hasApiKey) {
    return "missing_api_key";
  }
  return null;
}

export function publicFallbackProviderPlan(
  source: string | undefined,
  baseUrl: string | undefined,
  model: string | undefined,
  serverApiKeyCount: number,
): PublicFallbackProviderSpec[] | null {
  if (publicFallbackConfigError(source, baseUrl, model, serverApiKeyCount > 0)) return null;
  if (source === "siliconflow_free") {
    return [{
      displayName: "SiliconFlow Free",
      providerType: "siliconflow_free",
      baseUrl: "",
      model: "",
      priority: 1,
      usesServerApiKey: false,
      serverApiKeyIndex: null,
    }];
  }

  const keyedProviders = Array.from({ length: serverApiKeyCount }, (_, index) => ({
    displayName: baseUrl?.replace(/\/+$/, '') === GEMINI_PROXY_BASE_URL ? "Gemini Gateway" : (serverApiKeyCount > 1 ? `Public Free Tier ${index + 1}` : "Public Free Tier"),
    providerType: source!,
    baseUrl: baseUrl!,
    model: model!,
    priority: index + 1,
    usesServerApiKey: true,
    serverApiKeyIndex: index,
  }));

  return [
    ...keyedProviders,
    {
      displayName: "SiliconFlow Free Fallback",
      providerType: "siliconflow_free",
      baseUrl: "",
      model: "",
      priority: serverApiKeyCount + 1,
      usesServerApiKey: false,
      serverApiKeyIndex: null,
    },
  ];
}

/** Keep server credentials scoped to their intended public provider endpoint. */
export function publicFallbackApiKeys(
  baseUrl: string | undefined,
  env: { PUBLIC_FALLBACK_LLM_API_KEY?: string; PUBLIC_FALLBACK_LLM_API_KEY_2?: string; PUBLIC_FALLBACK_GEMINI_API_KEY?: string; PDFTR_GEMINI_PROXY_TOKEN?: string },
): string[] {
  const endpoint = baseUrl?.replace(/\/+$/, '');
  const keys = endpoint === GEMINI_PROXY_BASE_URL
    ? [env.PDFTR_GEMINI_PROXY_TOKEN]
    : endpoint === 'https://generativelanguage.googleapis.com/v1beta/openai'
    ? [env.PUBLIC_FALLBACK_GEMINI_API_KEY]
    : endpoint === 'https://ollama.com/v1'
      ? [env.PUBLIC_FALLBACK_LLM_API_KEY, env.PUBLIC_FALLBACK_LLM_API_KEY_2]
      : [];
  return keys.filter((key): key is string => !!key);
}
