import { host } from './realm.js'

const START = 'library.reading.'
const END = `@${host.account}`
const NOTED = `library.noted${END}`
const SETTLED = `library.settled${END}`
const BROWSER = `library.browser${END}`
const entries = new Map()

export const NOTHING = { revision: 0, book: null, tag: null, pages: {} }
export const browser = localStorage.getItem(BROWSER) ?? Math.random().toString(36).slice(2)
try { localStorage.setItem(BROWSER, browser) } catch {}

const nameOf = (id) => `${START}${id}${END}`
const fileNameOf = (id) => `library.file.${id}${END}`

export const fileOf = (id) => localStorage.getItem(fileNameOf(id))

export function noteFile(id, sha256) {
  try {
    if (sha256) localStorage.setItem(fileNameOf(id), sha256)
    else localStorage.removeItem(fileNameOf(id))
  } catch {}
}

export function entryOf(id) {
  if (!entries.has(id)) {
    try { entries.set(id, JSON.parse(localStorage.getItem(nameOf(id)))) } catch { return null }
  }
  return entries.get(id)
}

export function write(id, entry) {
  entries.set(id, entry)
  if (!entry) noteFile(id, null)
  try {
    if (entry) localStorage.setItem(nameOf(id), JSON.stringify(entry))
    else localStorage.removeItem(nameOf(id))
  } catch { unsettle() }
}

export const change = (id, patch) => write(id, { ...NOTHING, ...entryOf(id), ...patch })

export function noted() {
  const names = Array.from({ length: localStorage.length }, (_, k) => localStorage.key(k))
  const stored = names.filter((name) => name.startsWith(START) && name.endsWith(END)).map((name) => name.slice(START.length, -END.length))
  return [...new Set([...stored, ...entries.keys()])].filter(entryOf)
}

export function unsettle() {
  try { localStorage.setItem(NOTED, `${Date.now()} ${Math.random()}`) } catch { localStorage.setItem(SETTLED, 'no') }
}

export const isSettledNow = () => localStorage.getItem(NOTED) === localStorage.getItem(SETTLED)

export async function settleWith(check) {
  const at = localStorage.getItem(NOTED) ?? ''
  if (!await check()) return false
  localStorage.setItem(NOTED, localStorage.getItem(NOTED) ?? at)
  localStorage.setItem(SETTLED, at)
  return isSettledNow()
}
