import { itemOf } from './forms.js'
import { host } from './realm.js'

const OWN = '#panel :is([data-cover], [data-cloth])'
const [IVORY, INK, GOLD, NIGHT] = ['#efebe2', '#1f1d1a', '#d9ab5f', '#1d1b19']
const DARK = 0.5

const pictures = new Map()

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

export function putOnJackets(app) {
  const { shelf } = app
  const setLook = app.setLook.bind(app)
  let isOwn = false
  document.addEventListener('click', ({ target }) => {
    isOwn = !!target.closest?.(OWN)
    queueMicrotask(() => { isOwn = false })
  }, true)
  app.setLook = (meta, patch) => setLook(meta, isOwn ? { ...patch, own: 1 } : patch)

  for (const name of ['buildModel', 'ensureCover']) {
    const run = shelf[name].bind(shelf)
    shelf[name] = (entry, ...how) => {
      const { meta } = entry
      const cover = !meta.look?.own && entry.look === meta.look && coverOf(meta.id)
      if (cover) entry.look = dressed(meta.look, cover)
      return run(entry, ...how)
    }
  }
}
