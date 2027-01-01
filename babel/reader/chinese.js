const GAP = '\u00a0'
const HAN = /\p{Script=Han}/u
const BETWEEN = /(?<=(\S*\p{Script=Han}))\s+(?=(\p{Script=Han}\S*))/gu
const PAIRS = ['这這', '们們', '个個', '说說', '对對', '时時', '会會', '国國', '为為', '来來']
const SAMPLE = 20000
const WORDS = { 目錄: '目录', 註: '注' }

export const ownWords = Object.values(WORDS).join('')
export const ownWord = (text) => WORDS[text] ?? text
export const isChinese = (text) => HAN.test(text)
export const withGap = (title) => title.replace(BETWEEN, (space, before, after) => (before.length < 2 && after.length < 2 ? space : GAP))

export function isSimplified({ lang = '', blocks }) {
  if (/^zh-(?:hans|cn|sg)\b/i.test(lang)) return true
  if (/^zh-(?:hant|tw|hk|mo)\b/i.test(lang)) return false
  let text = ''
  for (const { runs } of blocks) {
    if (text.length > SAMPLE) break
    text += (runs ?? []).map(({ t = '' }) => t).join('')
  }
  const count = (k) => PAIRS.reduce((sum, pair) => sum + text.split(pair[k]).length - 1, 0)
  return count(0) > count(1)
}
