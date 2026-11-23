# PDFTR shared Free Gemini weekly capacity audit (2026-11-24 JST)

## User request and agreed scope
- User original verbatim: 「1をやろう」
- Previous confirmed decision: PDFTR (not Gemini gateway) owns ONE weekly budget shared by all PDFTR Free users.
- This audit is read-only research except authoring this document. It does not approve a numerical cap, model switch, billing change or production cutover.

## Observations confirmed on oligami-xubuntu
- Cloudflare deployed Gemini gateway Worker Secrets CLIENTS_JSON, GATEWAY_CLIENT_SHA256_PDFTR, and ONE GEMINI_API_KEY_* project credential; legacy PROJECTS_JSON absent. Listing only names does not expose keys. Additional API keys in the SAME Google project do not add provider quota.
- Gateway src/config.js defaults each environment-backed project to 3 RPM / 30 RPD and concurrent=1, a self-imposed local limit; NOT Google's actual account entitlement.
- Gateway dedicated PDFTR client skips the local project/client RPM/RPD accounting, retains concurrency and Google upstream cooldown. It cannot bypass Google provider rate limits.
- Staged PDFTR Worker PUBLIC_FALLBACK_LLM_MODEL is gemini-3-flash-preview; no production Gemini migration was performed in this audit.
- Read-only Google AI Studio browser quota dashboard at https://aistudio.google.com/rate-limit?timeRange=last-28-days: current authenticated browser session displays No Cloud Projects Available. Import chooser only showed no project candidates without a search term. The displayed account identifier does not contain the gateway key alias text, but the alias may not be an email. No Google account switch/import/project creation/billing change was committed.
- Read-only production PDFTR Cloudflare D1 aggregate from job_api_provider_snapshots, grouped by job with provider request count >0: 91 jobs; average 299.2, maximum 20,841; 56 up to 3 requests, 6 between 4 and 30, 29 over 30, 11 over 140, 8 over 210. Historical counts may include failed/repeated attempts and do not prove Gemini token usage.

## Authoritative external sources
- Google Gemini API rate-limit docs: https://ai.google.dev/gemini-api/docs/rate-limits — enforced project/model RPM, input TPM, RPD, potentially TPD; RPD resets midnight Pacific. Active per-project numbers only in Google AI Studio.
- Google API pricing: https://ai.google.dev/gemini-api/docs/pricing — Gemini 3 Flash Preview text Free Tier is free of charge; free input/output may be used to improve Google products. Pricing does not establish project's actual quotas or PDFTR privacy acceptance.
- Google model deprecations: https://ai.google.dev/gemini-api/docs/deprecations — gemini-3-flash-preview has no shutdown date announced in the referenced document but recommends gemini-3.6-flash as replacement. Model selection needs real Free eligibility, quality and current limits; no switch authorized.

## Technical conclusion (assistant analysis, not user-approved numeric policy)
Setting an evidence-based weekly numerical limit remains BLOCKED because real Gemini project-specific Free RPM/TPM/RPD figures have not been retrieved. Do not substitute Gateway 30 RPD default, public anecdotes, model discovery or another project's quota. There is only one Google project credential currently; no independently verified larger pool.
PDFTR's existing weekly D1 counter limits aggregate admitted request attempts but does not enforce individual per-job fairness, daily provider capacity, or TPM. For actual model daily RPD L and a user-approved allocation share f, an illustrative weekly ceiling is 7 * floor(f * L). It is not a real reservation of Google's resources; without current actual quotas and observed non-PDFTR usage do not select L, f or a number.

## Next action
1. In Google AI Studio using the account owning the currently configured API key project, open the Rate Limit page; import that existing Google Cloud project by known project name/ID if missing; never create a project or enable Paid as a shortcut.
2. Record non-secret active Free RPM, TPM, RPD and observed usage for chosen translation model (gemini-3-flash-preview or a verified Free successor).
3. Choose reserve for other gateway clients, shared weekly PDFTR budget and per-job admission guard, accounting for DSH usage and historically large PDF request counts.
4. Only with a grounded numeric value, set PDFTR_FREE_WEEKLY_REQUEST_LIMIT as part of a controlled release alongside separate Secrets, synthetic full PDF, privacy notice and rollback.

STATUS: RESEARCHED / GOOGLE PROJECT NOT VISIBLE IN CURRENT AI STUDIO SESSION / NO NUMERIC CAP / NO PRODUCTION CHANGE.
