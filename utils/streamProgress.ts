type EstimateStreamingProgressOptions = {
  charCount: number;
  chunkCount: number;
  startedAt: number;
  minProgress?: number;
  maxProgress?: number;
  expectedChars?: number;
  signalRatio?: number;
  now?: number;
};

const clamp = (value: number, min: number, max: number) => {
  if (Number.isNaN(value)) return min;
  return Math.min(max, Math.max(min, value));
};

export function estimateStreamingProgress({
  charCount,
  chunkCount,
  startedAt,
  minProgress = 8,
  maxProgress = 92,
  expectedChars,
  signalRatio,
  now = Date.now(),
}: EstimateStreamingProgressOptions): number {
  const safeMin = clamp(minProgress, 0, 100);
  const safeMax = clamp(maxProgress, safeMin, 100);
  if (safeMax === safeMin) return safeMin;

  const safeChars = Math.max(0, charCount);
  const safeChunks = Math.max(0, chunkCount);
  const elapsedMs = Math.max(0, now - startedAt);

  const normalizedExpectedChars = expectedChars && expectedChars > 0
    ? expectedChars
    : Math.max(2400, safeChars * 2.6, 1);

  const charRatio = clamp(safeChars / normalizedExpectedChars, 0, 1);
  const chunkRatio = 1 - Math.exp(-safeChunks / 18);
  const timeRatio = 1 - Math.exp(-elapsedMs / 32000);
  const normalizedSignalRatio = typeof signalRatio === "number"
    ? clamp(signalRatio, 0, 1)
    : null;

  let weightedSum = charRatio * 0.5 + chunkRatio * 0.22 + timeRatio * 0.18;
  let totalWeight = 0.9;
  if (normalizedSignalRatio !== null) {
    weightedSum += normalizedSignalRatio * 0.3;
    totalWeight += 0.3;
  }

  const blendedRatio = clamp(weightedSum / totalWeight, 0, 1);
  const easedRatio = Math.pow(blendedRatio, 1.35);
  const rawProgress = safeMin + (safeMax - safeMin) * easedRatio;

  const warmupCap = safeMin + safeChunks * 3.2 + Math.sqrt(safeChars) * 0.26;
  return Math.round(clamp(Math.min(rawProgress, warmupCap), safeMin, safeMax));
}
