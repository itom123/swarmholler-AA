import { listBooks } from '../js/store.js?engine'

let opened = null

function database() {
  opened ??= listBooks().then(() => new Promise((done, failed) => {
    const request = indexedDB.open('folio-library')
    request.onsuccess = () => done(request.result)
    request.onerror = () => failed(request.error)
  }))
  return opened
}

async function use(mode, job) {
  const store = (await database()).transaction('files', mode).objectStore('files')
  return new Promise((done, failed) => {
    const request = job(store)
    request.onsuccess = () => done(request.result)
    request.onerror = () => failed(request.error)
  })
}

export const blobOf = (kept, type) => (kept instanceof ArrayBuffer ? new Blob([kept], { type }) : kept)
const bytesOf = (blob) => (blob instanceof Blob ? blob.arrayBuffer() : blob)

export async function asFilesOrBytes(parts, job) {
  try { return await job(...parts) } catch {
    return job(...await Promise.all(parts.map(bytesOf)))
  }
}

export const ids = async () => new Set(await use('readonly', (store) => store.getAllKeys()))
export const put = (id, blob) => asFilesOrBytes([blob], (kept) => use('readwrite', (store) => store.put({ id, blob: kept })))
export const remove = (id) => use('readwrite', (store) => store.delete(id))
