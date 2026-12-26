import * as engine from '../vendor/pdfjs/pdf.min.mjs?engine'
import { PIECE } from './source.js'

export * from '../vendor/pdfjs/pdf.min.mjs?engine'

const MARK = 'library-book:'
const LONGEST_TICKET = 120
const sources = new Map()

export function ticketOf(id, source) {
  sources.set(MARK + id, source)
  return new TextEncoder().encode(MARK + id).buffer
}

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
  return source ? engine.getDocument({ ...rest, range: new Pieces(source), rangeChunkSize: PIECE, disableStream: true }) : engine.getDocument(options)
}
