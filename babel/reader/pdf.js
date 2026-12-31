import * as engine from '../vendor/pdfjs/pdf.min.mjs?engine'
import { Borrowed } from './source.js'

export * from '../vendor/pdfjs/pdf.min.mjs?engine'

const MARK = 'library-book:'
const LONGEST_TICKET = 120
const sources = new Map()

export function ticketOf(id, source) {
  sources.set(MARK + id, source)
  return new TextEncoder().encode(MARK + id).buffer
}

export const inPieces = (id, source) => ({ id, source, size: source.size, type: 'application/pdf', arrayBuffer: async () => ticketOf(id, source) })

function borrow(event) {
  if (!event.data?.lent) return
  event.stopImmediatePropagation()
  ticketOf(event.data.lent, new Borrowed(event.data))
}

if (typeof document === 'undefined') self.addEventListener('message', borrow)

class Pieces extends engine.PDFDataRangeTransport {
  constructor(source) {
    super(source.size, null)
    this.source = source
  }

  async requestDataRange(begin, end) {
    const bytes = await this.source.read(begin, end).catch((failure) => {
      if (this.over) return
      console.warn('book', failure.message)
      this.source.refuse(failure)
    })
    if (!bytes || this.over) return
    try { this.onDataRange(begin, bytes) } catch { }
  }

  abort() {
    this.over = true
  }
}

export function getDocument(options) {
  const { data, ...rest } = options
  const source = data && data.length <= LONGEST_TICKET ? sources.get(new TextDecoder().decode(data)) : null
  return source ? engine.getDocument({ ...rest, range: new Pieces(source), rangeChunkSize: source.piece, disableStream: true }) : engine.getDocument(options)
}
