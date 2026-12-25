import * as engine from '../js/store.js?engine'
import * as files from './files.js'
import { isPages, itemOf, otherOf } from './forms.js'
import { ticketOf } from './pdf.js'
import { begin, bookOf, dropFileWith, gone, inFront, know, note, noteMarks } from './place.js'
import { host } from './realm.js'
import { Source } from './source.js'

export * from '../js/store.js?engine'

const READ_IN_PIECES = 24e6
const sources = new Map()
const here = new Set()
let guest = null
let plain = false

export const addressOf = (id) => `/api/v2/items/${itemOf(id)}/${isPages(id) ? 'pages.pdf' : 'download'}`
export const isHere = (id) => here.has(id)

function settleHere(id, there) {
  if (there) here.add(id)
  else here.delete(id)
  localStorage.setItem(`library.here@${host.account}`, JSON.stringify([...here]))
}

export const ready = files.ids().then((ids) => { ids.forEach((id) => here.add(id)); settleHere('', false) }, () => {})
export const sourceOf = (id) => sources.get(id)

export const listBooks = async () => inFront(know(await engine.listBooks()))

export function putBook(book) {
  note(book)
  return engine.putBook(book)
}

export function putBooks(list) {
  list.forEach((book) => note(book))
  return engine.putBooks(list)
}

export async function receive(arrival, job) {
  guest = arrival
  try { return await job() } finally { guest = null }
}

export async function addBook(book, file, cover, made) {
  guest.dress(book)
  begin(book)
  if (guest.source) sources.set(book.id, guest.source)
  else sources.delete(book.id)
  const whole = made ? file : guest.blob
  const add = (kept, picture, src) => engine.addBook(book, kept, picture, made && { ...made, src })
  await files.asFilesOrBytes([whole, cover, made?.src], add).catch((failure) => {
    if (made) throw failure
    sources.set(book.id, guest.source ?? new Source({ size: whole.size, url: addressOf(book.id), blob: whole }))
    return add(null, null)
  })
  settleHere(book.id, true)
}

export async function getFile(id) {
  const blob = files.blobOf(await engine.getFile(id), 'application/pdf')
  if (plain || blob && blob.size <= READ_IN_PIECES) return blob
  if (!blob && !isHere(id)) return undefined
  if (!sources.has(id)) sources.set(id, new Source({ size: blob?.size ?? bookOf(id).size, url: addressOf(id), blob: blob ?? null }))
  const source = sources.get(id)
  return { size: source.size, type: 'application/pdf', arrayBuffer: async () => ticketOf(id, source) }
}

export const getCover = async (id) => files.blobOf(await engine.getCover(id), 'image/jpeg')

export async function getMade(id) {
  const made = await engine.getMade(id)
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

export function putMarks(id, page, strokes) {
  noteMarks(id)
  return engine.putMarks(id, page, strokes)
}

export async function resetBook(book, file, made, marks, cover) {
  if (!bookOf(book.id)) return
  note(book, true)
  await files.asFilesOrBytes([file, made.src, cover], (kept, src, picture) => engine.resetBook(book, kept, { ...made, src }, marks, picture))
}

export async function turnBook(book, marks) {
  if (!bookOf(book.id)) return
  note(book, true)
  await engine.turnBook(book, marks)
}

export async function deleteBook(id) {
  const forms = [id, otherOf(id)]
  forms.forEach(gone)
  for (const form of forms) {
    sources.delete(form)
    settleHere(form, false)
    await engine.deleteBook(form)
  }
}

dropFileWith(forgetFile)

export const persist = async () => (navigator.userAgentData ? engine.persist() : false)
