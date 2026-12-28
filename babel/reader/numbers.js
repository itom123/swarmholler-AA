import { Numbers } from '../js/text.js'
import { printOf } from '../js/textbook.js'
import { isPrinted, pageWith } from './printed.js'

const SETTER = '/type/worker.js'
const plain = new Set()

window.Worker = class extends Worker {
  constructor(address, ...how) {
    const isSetter = new URL(address, location.href).pathname.endsWith(SETTER)
    super(isSetter ? new URL('./setter.js', import.meta.url) : address, ...how)
    this.isSetter = isSetter
  }

  postMessage(message, ...how) {
    super.postMessage(this.isSetter && message.key ? { ...message, withPrints: !plain.has(message.key) } : message, ...how)
  }
}

export async function asBefore(blob, job) {
  const key = await printOf(await blob.arrayBuffer())
  plain.add(key)
  try { return await job() } finally { plain.delete(key) }
}

const { page } = Numbers.prototype
Numbers.prototype.page = function (name, ...how) {
  const { nums, rtl } = this.meta
  return (isPrinted(this.meta) && nums?.labels && pageWith(nums.labels, name, rtl)) || page.call(this, name, ...how)
}
