import { itemOf } from './forms.js'
import { host, wait } from './realm.js'

const OWN = '#panel :is([data-cover], [data-cloth])'
const [IVORY, INK, GOLD, NIGHT] = ['#efebe2', '#1f1d1a', '#d9ab5f', '#1d1b19']
const DARK = 0.5
const DRAWN_MS = 50

const pictures = new Map()
const worn = new WeakMap()
const records = new WeakMap()

const lightness = (hex) => {
  const [red, green, blue] = [1, 3, 5].map((at) => parseInt(hex.slice(at, at + 2), 16) / 255)
  return 0.2126 * red + 0.7152 * green + 0.0722 * blue
}

const coverOf = (id) => host.item(itemOf(id))?.cover ?? null

export function pictureOf(id, book) {
  const cover = coverOf(id)
  if (!cover) return null
  if (cover.print) return cover.print(book?.aspect ?? 2 / 3)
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

const hasOurs = (look, cover) => !!cover && (!look?.own || look.coverMode === 'image' && !!cover.url)

export function lookOf({ id, look }) {
  const cover = coverOf(id)
  if (!look || !hasOurs(look, cover)) return look
  return { ...(look.dyed ? { ...look, coverMode: 'image' } : dressed(look, cover)), first: cover.cloth }
}

function signOf(meta) {
  const cover = coverOf(meta.id)
  return hasOurs(meta.look, cover) ? `${cover.url ?? ''} ${lookOf(meta).cloth}` : null
}

function isWorn(entry) {
  const { model, meta, look } = entry
  const sign = signOf(meta)
  return !model || (worn.get(entry) ?? null) === sign && !(sign && look === meta.look)
}

function choiceOf({ id, look }, patch) {
  const cover = coverOf(id)
  if (cover && patch.coverMode === 'image') return { own: 0, dyed: 0, ...(look.home && look.home !== look.coverMode && { coverMode: look.home }) }
  if (!hasOurs(look, cover)) return { ...patch, own: 1 }
  if (!patch.coverMode) return { ...patch, dyed: patch.cloth === cover.cloth ? 0 : 1 }
  const { cloth, accent } = lookOf({ id, look })
  return { cloth, accent, ...patch, own: 1, home: look.coverMode }
}

function asShown(meta, job) {
  const { look } = meta
  meta.look = lookOf(meta)
  try { return job() } finally { meta.look = look }
}

const recordOf = (meta) => records.get(meta) ?? meta

function viewOf(meta) {
  const view = new Proxy(meta, { get: (record, name) => (name === 'look' ? lookOf(record) : record[name]) })
  records.set(view, meta)
  return view
}

const isPanelOf = ({ ui }, id) => ui.panelMode === 'details' && ui.detailsOf === id

function showAgain({ ui }, meta) {
  const { scrollTop } = document.getElementById('panel-body')
  ui.openDetails(meta)
  document.getElementById('panel-body').scrollTop = scrollTop
}

function dyeTiles({ ui }, meta) {
  const look = lookOf(meta)
  const panel = document.getElementById('panel-body')
  ui.cloths(panel.querySelector('.cloths'), look)
  for (const tile of panel.querySelectorAll('.kinds .pic')) tile.style.setProperty('--c', look.cloth)
}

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
  if (app.theme === 'color' && app.currentMeta()?.id === id) app.setTheme(entry.look)
  if (isPanelOf(app, id)) showAgain(app, entry.meta)
  app.invalidate()
}

export const freshenAll = (app) => Promise.all([...app.shelf.all.values()].map((entry) => freshen(app, entry)))

export function putOnJackets(app) {
  const { reader, shelf, ui } = app
  const setLook = app.setLook.bind(app)
  app.setLook = (shown, patch) => {
    const meta = recordOf(shown)
    const isChoice = patch.coverMode === 'own' || !!window.event?.target?.closest?.(OWN)
    const choice = isChoice ? choiceOf(meta, patch) : patch
    if (isChoice && coverOf(meta.id)) meta.look = { ...meta.look, first: coverOf(meta.id).cloth }
    setLook(meta, choice)
    if (app.theme === 'color') app.setTheme(lookOf(meta))
    if (isChoice && patch.coverMode && isPanelOf(app, meta.id)) dyeTiles(app, meta)
  }
  for (const name of ['setOwnCover', 'setBookPaper']) {
    const set = app[name].bind(app)
    app[name] = (meta, ...how) => set(recordOf(meta), ...how)
  }

  const bindAll = app.setMaterialAll.bind(app)
  app.setMaterialAll = async (kind) => {
    await bindAll(kind)
    await freshenAll(app)
  }
  const undoable = ui.undoable.bind(ui)
  ui.undoable = (sign, words, undo, ...how) => undoable(sign, words, async () => {
    await undo()
    await freshenAll(app)
  }, ...how)

  const openDetails = ui.openDetails.bind(ui)
  ui.openDetails = (meta) => (meta ? asShown(meta, () => openDetails(meta)) : openDetails(meta))
  const bookLooks = ui.bookLooks.bind(ui)
  ui.bookLooks = (meta, body, showCover) => bookLooks(viewOf(meta), body, () => asShown(meta, showCover))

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
    return meta ? asShown(meta, () => applyPaper(...how)) : applyPaper(...how)
  }
}
