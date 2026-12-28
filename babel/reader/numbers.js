import { Numbers } from '../js/text.js'
import { printOf } from '../js/textbook.js'
import { EDITION, isPrinted, pageWith } from './printed.js'

const SETTER = '/type/worker.js'
const older = new Map()

window.Worker = class extends Worker {
  constructor(address, ...how) {
    const isSetter = new URL(address, location.href).pathname.endsWith(SETTER)
    super(isSetter ? new URL('./setter.js', import.meta.url) : address, ...how)
    this.isSetter = isSetter
  }

  postMessage(message, ...how) {
    super.postMessage(this.isSetter && message.key ? { ...message, edition: older.get(message.key) ?? EDITION } : message, ...how)
  }
}

export async function inEdition(edition, blob, job) {
  const key = await printOf(await blob.arrayBuffer())
  older.set(key, edition)
  try { return await job() } finally { older.delete(key) }
}

const { page } = Numbers.prototype
Numbers.prototype.page = function (name, ...how) {
  const { nums, rtl } = this.meta
  return (isPrinted(this.meta) && nums?.labels && pageWith(nums.labels, name, rtl)) || page.call(this, name, ...how)
}
