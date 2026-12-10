/** Safely interpret the sanitized per-attempt progress metadata from the Worker. */
export function jobAttemptNumber(metadata: unknown): number | null {
  let value: unknown = metadata;
  if (typeof value === 'string') {
    try { value = JSON.parse(value); }
    catch { return null; }
  }
  if (value === null || typeof value !== 'object') return null;
  const attempt = (value as Record<string, unknown>).attempt_number;
  return typeof attempt === 'number' && Number.isSafeInteger(attempt)
    && attempt > 0 && attempt <= 1000 ? attempt : null;
}
