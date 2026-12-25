const TO_THE_LIBRARY = 0.8

export type Journey = {
  toLibrary: (share: number | null) => number
  intoReader: (share: number) => number
}

export function journey(far: boolean): Journey {
  const start = far ? TO_THE_LIBRARY : 0
  let at = 0
  const on = (share: number) => (at = Math.max(at, Math.min(1, share)))
  return {
    toLibrary: (share) => on((share ?? 0) * TO_THE_LIBRARY),
    intoReader: (share) => on(start + (1 - start) * share),
  }
}
