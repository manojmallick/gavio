/** Parse bounded timing hints from common provider rate-limit response headers. */

const RESET_HEADERS = [
  'x-ratelimit-reset-requests',
  'x-ratelimit-reset-tokens',
  'x-ratelimit-reset',
  'ratelimit-reset',
  'anthropic-ratelimit-requests-reset',
  'anthropic-ratelimit-tokens-reset',
] as const

function delayFromSeconds(value: string): number | undefined {
  const seconds = Number(value.trim())
  if (!Number.isFinite(seconds) || seconds < 0) return undefined
  const milliseconds = Math.ceil(seconds * 1000)
  return Number.isSafeInteger(milliseconds) ? milliseconds : undefined
}

function delayFromReset(value: string, nowMs: number): number | undefined {
  const trimmed = value.trim()
  if (!trimmed) return undefined

  const numeric = Number(trimmed)
  if (Number.isFinite(numeric) && numeric >= 0) {
    // Reset headers are usually durations. Large values are Unix timestamps.
    const targetMs = numeric >= 1_000_000_000_000
      ? numeric
      : numeric >= 1_000_000_000
        ? numeric * 1000
        : nowMs + numeric * 1000
    const delay = Math.max(0, Math.ceil(targetMs - nowMs))
    return Number.isSafeInteger(delay) ? delay : undefined
  }

  // OpenAI-compatible endpoints commonly return durations such as "1s" or "6m0s".
  const duration = /(?:\d+(?:\.\d+)?\s*(?:ms|s|m|h|d)\s*)+/i
  if (duration.test(trimmed)) {
    const token = /(\d+(?:\.\d+)?)\s*(ms|s|m|h|d)/gi
    let total = 0
    let consumed = ''
    for (const match of trimmed.matchAll(token)) {
      const amount = Number(match[1])
      const multiplier = { ms: 1, s: 1000, m: 60_000, h: 3_600_000, d: 86_400_000 }[
        match[2]!.toLowerCase() as 'ms' | 's' | 'm' | 'h' | 'd'
      ]
      total += amount * multiplier
      consumed += match[0]
    }
    if (consumed.replace(/\s/g, '').toLowerCase() === trimmed.replace(/\s/g, '').toLowerCase() &&
        Number.isSafeInteger(Math.ceil(total))) return Math.ceil(total)
  }

  const timestamp = Date.parse(trimmed)
  if (Number.isFinite(timestamp)) return Math.max(0, Math.ceil(timestamp - nowMs))
  return undefined
}

/** Return the largest valid provider wait hint, without retaining raw headers. */
export function providerRetryAfterMs(headers: Headers, nowMs = Date.now()): number | undefined {
  const values: number[] = []
  const retryAfterMs = headers.get('retry-after-ms')
  if (retryAfterMs !== null) {
    const value = Number(retryAfterMs.trim())
    if (Number.isFinite(value) && value >= 0 && Number.isSafeInteger(Math.ceil(value))) {
      values.push(Math.ceil(value))
    }
  }
  const retryAfter = headers.get('retry-after')
  if (retryAfter !== null) {
    const seconds = delayFromSeconds(retryAfter)
    const date = Date.parse(retryAfter)
    if (seconds !== undefined) values.push(seconds)
    else if (Number.isFinite(date)) values.push(Math.max(0, Math.ceil(date - nowMs)))
  }
  for (const name of RESET_HEADERS) {
    const value = headers.get(name)
    if (value !== null) {
      const delay = delayFromReset(value, nowMs)
      if (delay !== undefined) values.push(delay)
    }
  }
  return values.length > 0 ? Math.max(...values) : undefined
}
