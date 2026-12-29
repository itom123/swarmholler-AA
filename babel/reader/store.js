import { drop as dropPages } from '../js/pagestore.js'
import * as engine from '../js/store.js?engine'
import { drop as dropWords } from '../js/textstore.js'
import * as files from './files.js'
import { isPages, itemOf } from './forms.js'
import { isSetLike } from './merge.js'
import { pictureOf } from './jacket.js'
import { fileOf, noteFile } from './ledger.js'
import { ticketOf } from './pdf.js'
import { allOf, alone, begin, bookOf, dropFileWith, gone, inFront, isOffSince, know, note, noteMarks } from './place.js'
import { number } from './printed.js'
import { host } from './realm.js'
import { Source } from './source.js'

export * from '../js/store.js?engine'

const READ_IN_PIECES = 24e6
const sources = new Map()
const here = new Set()
let guest = null
let arriving = Promise.resolve()
let plain = false
let read = Promise.resolve()
let relay = () => {}
let laid = {}

export const relayWith = (job) => { relay = job }

export const addressOf = (id) => `/api/v2/items/${itemOf(id)}/${isPages(id) ? 'pages.pdf' : 'download'}`
export const isHere = (id) => here.has(id)
export const isCurrent = (id, item) => isHere(id) && (!item?.file || fileOf(id) === item.file)

function settleHere(id, there) {
  if (there) here.add(id)
  else here.delete(id)
  localStorage.setItem(`library.here@${host.account}`, JSON.stringify([...here]))
}

export const ready = files.ids().then((ids) => { ids.forEach((id) => here.add(id)); settleHere('', false) }, () => {})
export const sourceOf = (id) => sources.get(id)

export const listBooks = async () => inFront(await know())
export const getMarks = (id) => (read = engine.getMarks(id))
export const marksRead = () => read.then(() => {}, () => {})

const unlessGone = async (id, job) => (bookOf(id) ? job() : undefined)

export const putBook = (book) => unlessGone(book.id, () => {
  note(book)
  return engine.putBook(book)
})

export function putBooks(list) {
  const known = list.filter(({ id }) => bookOf(id))
  known.forEach((book) => note(book))
  return engine.putBooks(known)
}

export function receive(arrival, job) {
  const done = arriving.then(async () => {
    guest = arrival
    try { return await job() } finally { guest = null }
  })
  arriving = done.catch(() => {})
  return done
}

export function addBook(book, file, cover, made) {
  const arrival = guest
  const { id, since, source, blob, file: sha256 } = arrival
  return alone(id, async () => {
    if (isOffSince(id, since)) throw new Error('This book was taken off.')
    arrival.isLate = !isSetLike(bookOf(id) ?? {}, book)
    if (arrival.isLate) return
    arrival.dress(book)
    number(book, made)
    begin(book, arrival.fromRead === true)
    if (source) sources.set(id, source)
    else sources.delete(id)
    if (sha256 && isHere(id)) await Promise.all([dropPages(id), dropWords(id)])
    const whole = made ? file : blob
    const add = (kept, picture, src) => engine.addBook(book, kept, picture, made && { ...made, src })
    await files.asFilesOrBytes([whole, cover, made?.src], add).catch((failure) => {
      if (made) throw failure
      sources.set(id, source ?? new Source({ size: whole.size, url: addressOf(id), blob: whole }))
      return add(null, null)
    })
    settleHere(id, !!bookOf(id))
    if (bookOf(id)) noteFile(id, sha256)
  })
}

export async function getFile(id) {
  const blob = files.blobOf(await engine.getFile(id), 'application/pdf')
  if (plain || blob && blob.size <= READ_IN_PIECES) return blob
  if (!blob && !isHere(id)) return undefined
  if (!sources.has(id)) sources.set(id, new Source({ size: blob?.size ?? bookOf(id).size, url: addressOf(id), blob: blob ?? null }))
  const source = sources.get(id)
  return { size: source.size, type: 'application/pdf', arrayBuffer: async () => ticketOf(id, source) }
}

export const getCover = async (id) => await pictureOf(id, bookOf(id)) ?? files.blobOf(await engine.getCover(id), 'image/jpeg')

export async function getMade(id) {
  const made = await engine.getMade(id)
  laid = { id, map: made?.map }
  return made && { ...made, blob: files.blobOf(made.blob, 'application/pdf'), src: files.blobOf(made.src, 'application/octet-stream') }
}

export async function withPlainFiles(job) {
  plain = true
  try { return await job() } finally { plain = false }
}

export const keepWhole = (id, blob) => files.put(id, blob)

export async function forgetFile(id) {
  sources.delete(id)
  settleHere(id, false)
  await files.remove(id)
}

export const putMarks = (id, page, strokes) => unlessGone(id, () => {
  noteMarks(id)
  return engine.putMarks(id, page, strokes)
})

export const resetBook = (book, file, made, marks, cover) => unlessGone(book.id, () => {
  if (laid.id === book.id) relay(book, laid.map, made.map)
  number(book, made)
  note(book, true)
  return files.asFilesOrBytes([file, made.src, cover], (kept, src, picture) => engine.resetBook(book, kept, { ...made, src }, marks, picture))
})

export const turnBook = (book, marks) => unlessGone(book.id, () => {
  note(book, true)
  return engine.turnBook(book, marks)
})

export async function deleteBook(id) {
  const forms = allOf(id)
  forms.forEach(gone)
  await Promise.all(forms.map((form) => {
    sources.delete(form)
    settleHere(form, false)
    return alone(form, () => engine.deleteBook(form))
  }))
}

dropFileWith(forgetFile)

export const persist = async () => (navigator.userAgentData ? engine.persist() : false)
