const letters = new Intl.Segmenter(undefined, { granularity: 'grapheme' })
const words = new Intl.Segmenter(undefined, { granularity: 'word' })
const EAST = /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Hangul}]/u
const OPEN = /[「『（【《〈“‘(\[]$/u
const CLOSE = /^[、。！？，；：」』）】》〉”’.,;:!?\])・ー々ぁぃぅぇぉっゃゅょァィゥェォッャュョ]/u

export function initialsOf(title: string) {
  const marks: string[] = []
  for (const { segment, isWordLike } of words.segment(title)) {
    if (!isWordLike) continue
    for (const { segment: letter } of letters.segment(segment)) {
      marks.push(letter)
      if (marks.length === 2) return marks.join('')
      if (!EAST.test(letter)) break
    }
  }
  return marks.join('') || '·'
}

export function languageOf(language: string, text: string) {
  const code = language.trim().replaceAll('_', '-')
  if (/^[a-z]{2,3}(-[a-z\d]{2,8})*$/i.test(code) && code !== 'und') return code.toLowerCase()
  if (/japanese/i.test(code) || /[\p{Script=Hiragana}\p{Script=Katakana}]/u.test(text)) return 'ja'
  if (/korean/i.test(code) || /\p{Script=Hangul}/u.test(text)) return 'ko'
  if (/traditional chinese/i.test(code)) return 'zh-hant'
  return EAST.test(text) ? 'zh' : ''
}

export function typeface(lang: string) {
  if (/^(ja|jpn)\b/.test(lang)) return '"Hiragino Mincho ProN", "Yu Mincho", "Noto Serif JP", serif'
  if (/^(ko|kor)\b/.test(lang)) return '"AppleMyungjo", Batang, "Noto Serif KR", serif'
  if (/^zh-(hant|tw|hk|mo)\b/.test(lang)) return '"Songti TC", "Noto Serif TC", PMingLiU, serif'
  return '"Songti SC", "Noto Serif SC", SimSun, serif'
}

type Measure = (text: string) => number

function piecesOf(text: string) {
  const pieces: string[] = []
  for (const { segment } of words.segment(text.trim().replace(/\s+/g, ' '))) {
    const units = EAST.test(segment) && !/\p{Script=Hangul}/u.test(segment) ? Array.from(letters.segment(segment), (part) => part.segment) : [segment]
    for (const unit of units) {
      if (pieces.length && (CLOSE.test(unit) || OPEN.test(pieces.at(-1)!) || unit === ' ')) pieces[pieces.length - 1] += unit
      else pieces.push(unit)
    }
  }
  return pieces
}

export function uprightTitle(text: string) {
  if (!/^[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{M}々]+$/u.test(text) || CLOSE.test(text)) return null
  const glyphs = Array.from(letters.segment(text), ({ segment }) => segment)
  return glyphs.length <= 8 && !glyphs.some((glyph) => CLOSE.test(glyph) && glyph !== '々') ? glyphs : null
}

export function linesOf(text: string, measure: Measure, width: number, limit: number, split = true) {
  const pieces = piecesOf(text)
  if (!split && pieces.some((piece) => measure(piece.trimEnd()) > width)) return { lines: [], shortened: true }
  const wrap = (across: number) => {
    const lines: string[] = []
    let line = ''
    for (const piece of pieces) {
      if (line && measure((line + piece).trimEnd()) > across) {
        lines.push(line.trimEnd())
        line = ''
      }
      if (measure(piece.trimEnd()) > width) {
        for (const { segment } of letters.segment(piece)) {
          if (line && measure((line + segment).trimEnd()) > width) {
            lines.push(line.trimEnd())
            line = ''
            if (lines.length > limit) return lines
          }
          line += segment
        }
      } else line += piece
      if (lines.length > limit) break
    }
    if (line.trim()) lines.push(line.trimEnd())
    return lines
  }
  let lines = wrap(width)
  if (lines.length > limit) {
    lines.length = limit
    const last = [...letters.segment(lines[limit - 1])].map(({ segment }) => segment)
    while (last.length && measure(last.join('') + '…') > width) last.pop()
    lines[limit - 1] = last.join('').trimEnd() + '…'
    return { lines, shortened: true }
  }
  if (lines.length > 1) {
    for (const scale of [0.94, 0.88, 0.82, 0.76, 0.7]) {
      const next = wrap(width * scale)
      if (next.length !== lines.length) break
      lines = next
    }
  }
  return { lines, shortened: false }
}
