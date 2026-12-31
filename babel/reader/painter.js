import { Painter } from '../js/painter.js'
import { ticketOf } from './pdf.js'
import { lend } from './source.js'

const { ask, leave } = Painter.prototype

Painter.prototype.ask = function (what, how, ...rest) {
  const { id, source } = how.file ?? {}
  if (!source || !this.worker) return ask.call(this, what, how, ...rest)
  this.lent = lend(source)
  this.worker.postMessage({ lent: id, size: source.size, port: this.lent.port }, [this.lent.port])
  return ask.call(this, what, { ...how, file: new Blob([ticketOf(id, source)]) }, ...rest)
}

Painter.prototype.leave = function (...why) {
  this.lent?.stop()
  leave.apply(this, why)
}
