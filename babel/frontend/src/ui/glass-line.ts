import type { GlassLens, Rgb } from '@/components/liquid-glass/engine'

const BLACK: Rgb = [0, 0, 0]
const WHITE: Rgb = [1, 1, 1]
const LINE = { width: 0.3, onLight: 0.08, onDark: 0.79 }

export function frameToLine(lens: GlassLens | null): GlassLens | null {
  if (!lens?.frame) return lens
  const { frame, blob, ...glass } = lens
  const dark = frame.hairlineCap === 0
  const alpha = dark ? LINE.onDark : LINE.onLight
  return {
    ...glass,
    ...(frame.body > 0 && { border: dark ? WHITE : BLACK, borderAlpha: alpha * frame.body, borderWidth: LINE.width }),
    blob: blob?.material ? { ...blob, material: { ...blob.material, borderAlpha: alpha, borderWidth: LINE.width, borderShade: dark ? 1 : 0 } } : blob,
  }
}
