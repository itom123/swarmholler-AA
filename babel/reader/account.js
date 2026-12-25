import { host } from './realm.js'

const token = () => decodeURIComponent(document.cookie.match(/(?:^|; )babel_csrf=([^;]*)/)?.[1] ?? '')

export async function call(method, path, body, more) {
  const answer = await fetch(`/api/v2${path}`, {
    method,
    cache: 'no-store',
    credentials: 'same-origin',
    headers: { 'X-CSRF-Token': token(), 'X-Library-Account': String(host.account), ...(body && { 'Content-Type': 'application/json' }) },
    body: body && JSON.stringify(body),
    ...more,
  })
  const data = await answer.json().catch(() => null)
  if (!answer.ok) throw Object.assign(new Error(data?.error?.message ?? `HTTP ${answer.status}`), { status: answer.status, code: data?.error?.code, record: data?.record })
  return data
}

export const ask = (method, path, ...rest) => call(method, `/reading${path}`, ...rest)

export function tagOf(text) {
  let a = 0xdeadbeef
  let b = 0x41c6ce57
  for (let i = 0; i < text.length; i += 1) {
    const code = text.charCodeAt(i)
    a = Math.imul(a ^ code, 2654435761)
    b = Math.imul(b ^ code, 1597334677)
  }
  a = Math.imul(a ^ (a >>> 16), 2246822507) ^ Math.imul(b ^ (b >>> 13), 3266489909)
  b = Math.imul(b ^ (b >>> 16), 2246822507) ^ Math.imul(a ^ (a >>> 13), 3266489909)
  return `${text.length.toString(36)}-${(4294967296 * (2097151 & b) + (a >>> 0)).toString(36)}`
}

const through = (data, stream) => new Response(new Blob([data]).stream().pipeThrough(stream))
const rowsOf = (marks) => [...marks].filter(([, strokes]) => strokes.length).sort((a, b) => a[0] - b[0])

export function tagOfMarks(marks) {
  const rows = rowsOf(marks)
  return rows.length ? tagOf(JSON.stringify(rows)) : null
}

export const pageTags = (marks) => Object.fromEntries(rowsOf(marks).map(([page, strokes]) => [page, tagOf(JSON.stringify(strokes))]))

export async function packMarks(marks) {
  const rows = rowsOf(marks)
  if (!rows.length) return { tag: null, data: null }
  const text = JSON.stringify(rows)
  const bytes = new Uint8Array(await through(text, new CompressionStream('gzip')).arrayBuffer())
  let raw = ''
  for (let i = 0; i < bytes.length; i += 0x8000) raw += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
  return { tag: tagOf(text), data: btoa(raw) }
}

export async function unpackMarks(data) {
  if (!data) return new Map()
  return new Map(await through(Uint8Array.from(atob(data), (c) => c.charCodeAt(0)), new DecompressionStream('gzip')).json())
}
