export const host = window.parent === window ? null : window.parent.libraryReader

if (!host) {
  location.replace('/read')
  throw new Error('The reader opens inside the library.')
}

const own = (name) => (/^folio[.-]/.test(name) ? `${name}@${host.account}` : name)

const { open } = IDBFactory.prototype
IDBFactory.prototype.open = function (name, ...rest) {
  return open.call(this, own(name), ...rest)
}
for (const method of ['getItem', 'setItem', 'removeItem']) {
  const plain = Storage.prototype[method]
  Storage.prototype[method] = function (key, ...rest) {
    return plain.call(this, own(key), ...rest)
  }
}

function takesFiles() {
  return new Promise((answer) => {
    const request = indexedDB.open('library.reader.trial')
    request.onupgradeneeded = () => request.result.createObjectStore('files')
    request.onerror = () => answer(false)
    request.onsuccess = () => {
      try {
        const trial = request.result.transaction('files', 'readwrite').objectStore('files').put(new Blob(['x']), 1)
        trial.onsuccess = () => answer(true)
        trial.onerror = () => answer(false)
      } catch { answer(false) }
    }
  })
}

function refuseFiles() {
  const { put } = IDBObjectStore.prototype
  IDBObjectStore.prototype.put = function (value, ...rest) {
    if (Object.values(value).some((part) => part instanceof Blob)) throw new DOMException('This window keeps no files.', 'DataCloneError')
    return put.call(this, value, ...rest)
  }
}

export const prepared = takesFiles().then((yes) => { if (!yes) refuseFiles() })

if (navigator.serviceWorker) navigator.serviceWorker.register = () => Promise.reject(new Error('The reader has no service worker.'))

const away = Object.getOwnPropertyDescriptor(Document.prototype, 'hidden').get
let shown = false
let holds = 0
let lent = false
Object.defineProperty(document, 'hidden', { configurable: true, get: () => !shown || (holds > 0 && !lent) || away.call(document) })

export const isShown = () => shown

export function whenShown(job) {
  if (shown) job()
  else document.addEventListener('visibilitychange', () => whenShown(job), { once: true })
}

export function show(on) {
  if (shown === on) return
  shown = on
  document.dispatchEvent(new Event('visibilitychange'))
}

export function hold() {
  holds += 1
  let held = true
  return () => {
    if (held) holds -= 1
    held = false
  }
}

export const lend = (on) => { lent = on }

export const wait = (ms) => new Promise((done) => setTimeout(done, ms))
