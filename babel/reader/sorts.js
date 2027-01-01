const KINDS = ['song', 'kai']
const STAND_IN = 'noto-r'
const LETTERS = 0x24f
const isPoint = (sign) => sign >= 0x2000 && sign < 0x2100
const isHan = (sign) => (sign >= 0x2e80 && sign < 0xa000) || (sign >= 0xf900 && sign < 0xfb00) || (sign >= 0xfe30 && sign < 0xfe50) || (sign >= 0xff00 && sign < 0xfff0) || (sign >= 0x20000 && sign < 0x32400)
const NAMES = /<(?:\w+:)?(title|creator|contributor|publisher|source)\b[^>]*>([\s\S]*?)<\/(?:\w+:)?\1>/gi

export const packsIn = (index) => new Map(index.split('\n').flatMap((line, n) => [...line].map((sign) => [sign.codePointAt(0), n])))

export async function namesOf(archive) {
  const name = archive.names.find((one) => /\.opf$/i.test(one))
  return [...(name && await archive.text(name) || '').matchAll(NAMES)].map(([, , text]) => text).join('\n')
}

export async function sortsFor(words, packs, open) {
  const signs = [...new Set([...words.normalize('NFC')].map((sign) => sign.codePointAt(0)))].filter((sign) => sign > LETTERS && !isPoint(sign))
  if (!signs.length) return null
  const { at, known } = await packs().then((all) => ({ at: [...new Set(signs.filter((sign) => all.has(sign)).map((sign) => all.get(sign)))], known: all }))
  const each = async (names) => (await Promise.all(names.map((name) => open(name).catch(() => null)))).filter(Boolean)
  const [song, kai, spare] = await Promise.all([...KINDS.map((kind) => each(at.map((n) => `${kind}-${n}`))), each(signs.every((sign) => known.has(sign)) ? [] : [STAND_IN])])
  return { signs, song, kai, spare }
}

export function lend(type, { signs, song, kai, spare }, isBrush = false) {
  const has = (sign) => (face) => face.has(sign)
  for (const sign of signs) {
    if (type.faceFor(sign, 0)) continue
    const upright = (isBrush ? [...kai, ...song] : [...song, ...kai]).find(has(sign))
    if (isHan(sign) && upright) {
      if (!type.han) Object.assign(type, { han: new Map(), kai: new Map() })
      type.han.set(sign, upright)
      if (type.kai !== type.han) type.kai.set(sign, [...kai, ...song].find(has(sign)))
      continue
    }
    const face = [...spare, ...song, ...kai].find(has(sign))
    if (face) type.spare = [...type.spare, face]
  }
}
