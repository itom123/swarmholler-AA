import { itemOf } from './forms.js'
import { host, wait } from './realm.js'

const OWN = '#panel :is([data-cover], [data-cloth])'
const [IVORY, INK, GOLD, NIGHT] = ['#efebe2', '#1f1d1a', '#d9ab5f', '#1d1b19']
const DARK = 0.5
const DRAWN_MS = 50

const pictures = new Map()
const worn = new WeakMap()

const lightness = (hex) => {
  const [red, green, blue] = [1, 3, 5].map((at) => parseInt(hex.slice(at, at + 2), 16) / 255)
  return 0.2126 * red + 0.7152 * green + 0.0722 * blue
}

const coverOf = (id) => host.item(itemOf(id))?.cover ?? null

export function pictureOf(id, book) {
  const cover = coverOf(id)
  if (!cover) return null
  if (cover.print) return book?.look?.own ? null : cover.print(book?.aspect ?? 2 / 3)
  if (!pictures.has(cover.url)) {
    const picture = fetch(cover.url, { credentials: 'same-origin' }).then((answer) => (answer.ok ? answer.blob() : null)).catch(() => null)
    picture.then((blob) => { if (!blob) pictures.delete(cover.url) })
    pictures.set(cover.url, picture)
  }
  return pictures.get(cover.url)
}

export function dressed(look, { cloth }) {
  const isDark = lightness(cloth) < DARK
  return { ...look, coverMode: 'image', cloth, ink: isDark ? IVORY : INK, accent: isDark ? GOLD : NIGHT }
}

const isDyed = ({ dyed, first, cloth }) => !!(dyed ?? (first && first !== cloth))
const isFree = (look, cover) => !look?.own || look.coverMode === 'image' && !!cover.url && !isDyed(look)

function lookOf({ id, look }) {
  const cover = coverOf(id)
  return cover && isFree(look, cover) ? dressed(look, cover) : look
}

function signOf({ id, look }) {
  const cover = coverOf(id)
  if (!cover) return null
  if (isFree(look, cover)) return `${cover.url ?? ''} ${cover.cloth}`
  return look.coverMode === 'image' && cover.url ? cover.url : null
}

const isWorn = (entry) => !entry.model || (worn.get(entry) ?? null) === signOf(entry.meta)

export async function freshen(app, entry) {
  const { id } = entry.meta
  if (!host.item(itemOf(id)) || isWorn(entry)) return
  const sign = signOf(entry.meta)
  if (sign && coverOf(id).url && !await pictureOf(id, entry.meta)) return
  while (entry.coverState === 'loading') await wait(DRAWN_MS)
  if (!host.item(itemOf(id)) || isWorn(entry) || signOf(entry.meta) !== sign) return
  const { reader, shelf } = app
  shelf.refreshEntry(entry.meta)
  if (reader.isOpen && reader.meta.id === id) reader.applyPaper()
  app.invalidate()
}

export const freshenAll = (app) => Promise.all([...app.shelf.all.values()].map((entry) => freshen(app, entry)))

export function putOnJackets(app) {
  const { reader, shelf } = app
  const setLook = app.setLook.bind(app)
  let isOwn = false
  document.addEventListener('click', ({ target }) => {
    isOwn = !!target.closest?.(OWN)
    queueMicrotask(() => { isOwn = false })
  }, true)
  app.setLook = (meta, patch) => setLook(meta, isOwn ? { ...patch, own: 1, dyed: patch.cloth ? 1 : 0 } : patch)

  const build = shelf.buildModel.bind(shelf)
  shelf.buildModel = (entry, ...how) => {
    if (!entry.model) {
      entry.look = lookOf(entry.meta)
      worn.set(entry, signOf(entry.meta))
    }
    return build(entry, ...how)
  }

  const cover = shelf.ensureCover.bind(shelf)
  shelf.ensureCover = (entry, ...how) => {
    if (entry.look === entry.meta.look) entry.look = lookOf(entry.meta)
    return cover(entry, ...how)
  }

  const refresh = shelf.refreshEntry.bind(shelf)
  shelf.refreshEntry = (meta, ...how) => {
    const entry = shelf.all.get(meta.id)
    const done = refresh({ ...meta, look: lookOf(meta) }, ...how)
    if (entry) {
      entry.meta = meta
      worn.set(entry, signOf(meta))
    }
    return done
  }

  const applyPaper = reader.applyPaper.bind(reader)
  reader.applyPaper = (...how) => {
    const { meta } = reader
    if (!meta) return applyPaper(...how)
    const { look } = meta
    meta.look = lookOf(meta)
    try { return applyPaper(...how) } finally { meta.look = look }
  }
}
