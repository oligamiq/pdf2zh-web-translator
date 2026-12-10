/** Per-attempt job progress must not inherit the previous engine's 99%. */
export function attemptEpoch(metadata: unknown): number {
  if (!metadata || typeof metadata !== 'object') return 0;
  const epoch = (metadata as Record<string, unknown>).attempt_epoch;
  return typeof epoch === 'number' && Number.isSafeInteger(epoch) && epoch > 0
    ? epoch : 0;
}

export function attemptNumber(metadata: unknown): number {
  if (!metadata || typeof metadata !== 'object') return 0;
  const number = (metadata as Record<string, unknown>).attempt_number;
  return typeof number === 'number' && Number.isSafeInteger(number) && number > 0
    && number <= 1000 ? number : 0;
}

export function parseAttemptEpoch(storedMetadata: unknown): number {
  if (typeof storedMetadata !== 'string') return 0;
  try {
    return attemptEpoch(JSON.parse(storedMetadata));
  } catch {
    return 0;
  }
}

export function nextJobProgress(
  oldPercent: number, oldEpoch: number, incomingPercent: unknown,
  incomingEpoch: number, status: string
): {percent: number; stale: boolean} {
  if (incomingEpoch > 0 && oldEpoch > 0 && incomingEpoch < oldEpoch) {
    return {percent: oldPercent, stale: true};
  }
  const numeric = typeof incomingPercent === 'number' && Number.isFinite(incomingPercent)
    ? incomingPercent : oldPercent;
  const requested = Math.max(0, Math.min(
    status === 'completed' ? 100 : 99, Math.round(numeric)
  ));
  if (status === 'completed') return {percent: 100, stale: false};
  if (status === 'running' && incomingEpoch > oldEpoch) {
    return {percent: requested, stale: false};
  }
  if (status === 'running') return {percent: Math.min(99, Math.max(oldPercent, requested)), stale: false};
  return {percent: requested, stale: false};
}
