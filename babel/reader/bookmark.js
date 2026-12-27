import * as place from './place.js'
import * as store from './store.js'

const LOST_MS = 5000

let app = null
const waiting = new Map()

const flagsIn = ({ bookmarks = [], flagNames }) => ({ bookmarks, flagNames: flagNames && { ...flagNames } })

function putBack(meta, { bookmarks, flagNames }) {
  const { reader } = app
  meta.bookmarks = bookmarks
  if (flagNames) meta.flagNames = flagNames
  else delete meta.flagNames
  store.putBook(meta).catch(() => {})
  if (!reader.isOpen || reader.meta !== meta) return
  reader.syncFlags()
  reader.updateBar()
}

async function save(meta) {
  if (!place.bookOf(meta.id)) throw new Error('This book is not on the shelf.')
  await store.putBook(meta)
}

async function mark(toggle) {
  const { reader, ui } = app
  const { meta } = reader
  if (!reader.isOpen || !meta) return
  const { id } = meta
  const line = waiting.get(id) ?? { safe: flagsIn(meta), count: 0, left: 0 }
  waiting.set(id, line)
  const mine = (line.count += 1)
  line.left += 1
  const before = flagsIn(meta).bookmarks.length
  toggle()
  const now = flagsIn(meta)
  const isAdded = now.bookmarks.length > before
  const isLast = () => line.count === mine
  try {
    await save(meta)
    line.safe = now
    if (!isLast()) return
    ui.toast(isAdded ? 'Bookmark added' : 'Bookmark removed')
    void place.flush()
  } catch (failure) {
    console.warn('book', failure.message)
    if (!isLast()) return
    putBack(meta, line.safe)
    ui.toast(`The bookmark could not be ${isAdded ? 'saved' : 'removed'}. Try again.`, LOST_MS)
  } finally {
    line.left -= 1
    if (!line.left) waiting.delete(id)
  }
}

export function connect(folio) {
  app = folio
  const { reader } = app
  const toggle = reader.toggleBookmark.bind(reader)
  reader.toggleBookmark = () => mark(toggle)
}
