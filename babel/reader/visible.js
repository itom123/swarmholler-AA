const UNSEEN = new Set([3, 7])
const WHOLE = 0.6

const areaOf = (m) => Math.abs(m[0] * m[3] - m[1] * m[2])
const by = (m, a) => [m[0] * a[0] + m[2] * a[1], m[1] * a[0] + m[3] * a[1], m[0] * a[2] + m[2] * a[3], m[1] * a[2] + m[3] * a[3], 0, 0]
const lettersIn = (glyphs) => (Array.isArray(glyphs) ? glyphs.reduce((sum, one) => sum + (typeof one === 'object' && one && !one.isSpace ? 1 : 0), 0) : 0)

export function isTypeSeen({ fnArray, argsArray }, OPS, [x0, y0, x1, y1]) {
  const shows = new Set([OPS.showText, OPS.showSpacedText, OPS.nextLineShowText, OPS.nextLineSetSpacingShowText])
  const covers = new Set([OPS.paintImageXObject, OPS.paintInlineImageXObject])
  const page = Math.abs((x1 - x0) * (y1 - y0))
  const saved = []
  let now = { m: [1, 0, 0, 1, 0, 0], mode: 0, alpha: 1 }
  let [seen, hidden] = [0, 0]
  for (let k = 0; k < fnArray.length; k += 1) {
    const [op, given] = [fnArray[k], argsArray[k]]
    if (op === OPS.save) saved.push(now)
    else if (op === OPS.restore || op === OPS.paintFormXObjectEnd) now = saved.pop() ?? now
    else if (op === OPS.transform) now = { ...now, m: by(now.m, given) }
    else if (op === OPS.paintFormXObjectBegin) {
      saved.push(now)
      if (given?.[0]) now = { ...now, m: by(now.m, given[0]) }
    } else if (op === OPS.setTextRenderingMode) now = { ...now, mode: given[0] }
    else if (op === OPS.setGState) now = { ...now, alpha: given[0].find(([name]) => name === 'ca')?.[1] ?? now.alpha }
    else if (shows.has(op)) {
      const letters = lettersIn(given.find(Array.isArray))
      if (UNSEEN.has(now.mode) || now.alpha === 0) hidden += letters
      else seen += letters
    } else if (covers.has(op) && now.alpha > 0 && areaOf(now.m) > WHOLE * page) [seen, hidden] = [0, hidden + seen]
  }
  return seen > hidden
}
