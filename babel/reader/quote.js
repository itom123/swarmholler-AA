import { nameIt } from '../js/icons.js'
import { notesOn } from '../js/textmarks.js'
import { plain } from '../js/text.js'
import { wordsUnder } from '../js/words.js'
import { itemOf } from './forms.js'
import { isPrinted, open } from './printed.js'
import { host } from './realm.js'
import * as store from './store.js'

const LEVEL = 0.009
const MARKS = '<svg viewBox="0 0 24 24" aria-hidden="true" fill="currentColor"><path id="quote-mark" d="M10.4 5.6C6.6 6.9 4.3 9.9 4.3 13.7c0 2.7 1.5 4.6 3.6 4.6 1.9 0 3.3-1.4 3.3-3.2 0-1.8-1.2-3.1-2.9-3.1-.4 0-.7.1-1 .2.4-2 1.7-3.7 3.9-4.7z"/><use href="#quote-mark" x="9.2"/></svg>'

const isBefore = ([, y, x], v, u) => (Math.abs(y - v) < LEVEL ? x <= u : y < v)

export function printedAt({ labels, begins }, page, v, u) {
  return begins.findLast((begin) => begin[0] === page && isBefore(begin, v, u))?.[3] ?? labels[page - 1]?.split('–')[0] ?? ''
}

export function printedFrom(prints, page, first, last) {
  const [from, to] = [first, last].map(({ v, u }) => printedAt(prints, page, v, u))
  return !from || from === to ? to : `${from}–${to}`
}

export const whole = (lines) => plain(lines.join(' ').replace(/(\p{L})[-\u00ad¬] (?=\p{Ll})/gu, '$1'))
export const inner = (words) => words.replace(/“/g, '‘').replace(/”/g, '’')

export function connect({ reader, ui }) {
  const picked = document.getElementById('picked')
  const button = Object.assign(document.createElement('button'), { type: 'button', className: 'ib', hidden: true, innerHTML: `${MARKS}<span></span>` })
  button.dataset.ours = 'quote'
  picked.querySelector('[data-act="copy"]').after(button)
  let prints = null
  const take = (made) => {
    open.prints = prints = made?.map?.prints ?? null
    if (prints && reader.solo) reader.resize()
  }

  const openText = reader.openText.bind(reader)
  reader.openText = () => {
    openText()
    open.prints = prints = null
    const { meta, visit } = reader
    const has = isPrinted(meta)
    document.body.toggleAttribute('data-prints', has)
    if (has) void store.getMade(meta.id).then((made) => { if (reader.meta === meta && reader.visit === visit) take(made) }, () => {})
  }

  const pageOf = () => {
    const { page, wash } = reader.picked
    const [first, last] = [wash[0], wash.at(-1)]
    return printedFrom(prints, page, { v: first.line.base, u: first.x0 + 0.002 }, { v: last.line.base, u: last.x1 - 0.002 })
  }

  const updateReaderBar = ui.updateReaderBar.bind(ui)
  ui.updateReaderBar = (state) => {
    updateReaderBar(state)
    if (!isPrinted(reader.meta)) return
    const names = [state.left, state.right].filter(Boolean).map((n) => reader.pageName(n))
    const ends = names.flatMap((name) => (name.startsWith('(') ? [name] : name.split('–')))
    const [from, to] = [ends[0] ?? '', ends.at(-1) ?? '']
    const [left, right] = ['rb-left', 'rb-right'].map((id) => document.getElementById(id))
    left.textContent = from
    right.textContent = from === to ? '' : to
    document.querySelector('#rb-pages i').hidden = from === to
  }

  const showPicked = ui.showPicked.bind(ui)
  ui.showPicked = () => {
    const page = prints && host.quote && reader.picked ? pageOf() : ''
    button.lastChild.textContent = page
    nameIt(button, `Copy as a quotation from page ${page}`)
    showPicked()
    button.hidden = !page
    ui.placePicked()
  }

  async function put(text, html) {
    try {
      const typed = (type, words) => new Blob([words], { type })
      await navigator.clipboard.write([new ClipboardItem({ 'text/plain': typed('text/plain', text), 'text/html': typed('text/html', html) })])
      ui.toast('Copied', 1200)
      return true
    } catch { return ui.copy(text) }
  }

  const escaped = (text) => text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  const quoted = (words, page) => {
    const note = host.quote(itemOf(reader.meta.id), page)
    const said = `“${inner(words)}”`
    return { text: `${said} ${note.text}`, html: `${escaped(said)} ${note.html}` }
  }

  button.addEventListener('click', async () => {
    if (!reader.picked || !prints) return
    const { text, html } = quoted(reader.pickedText(), pageOf())
    if (await put(text, html)) reader.dropPicked()
  })

  const pageOfNote = (page, { strokes }) => {
    const spot = ({ pts }, k) => ({ v: pts[pts.length - 1], u: pts[k] })
    const [first, last] = [strokes[0], strokes.at(-1)]
    return printedFrom(prints, page, spot(first, 0), spot(last, last.pts.length - 2))
  }

  const fillNotes = ui.fillNotes.bind(ui)
  ui.fillNotes = (box) => {
    fillNotes(box)
    if (!prints) return
    const lines = []
    const left = new Map()
    for (const row of box.querySelectorAll('[data-note]')) {
      const page = Number(row.dataset.page)
      if (!left.has(page)) left.set(page, notesOn(reader.ink.marks.get(page) ?? [], reader.ink.aspect).sort((a, b) => a.y - b.y))
      const note = left.get(page).shift()
      if (!note) return
      const name = pageOfNote(page, note)
      if (name) row.querySelector('.n').textContent = name
      if (note.color) lines.push({ page, note, name })
    }
    const copy = box.querySelector('[data-act="copy-notes"]')
    if (!copy || !host.quote) return
    copy.addEventListener('click', async (event) => {
      event.stopImmediatePropagation()
      const list = []
      for (const { page, note, name } of lines) {
        const words = await wordsOf(page, note)
        if (words) list.push(quoted(words, name))
      }
      if (list.length) void put(list.map(({ text }) => text).join('\n\n'), list.map(({ html }) => `<p>${html}</p>`).join(''))
    }, { capture: true })
  }

  async function wordsOf(page, { strokes }) {
    const isKnown = strokes.every(({ t }) => t != null)
    const text = isKnown ? null : await new Promise((done) => { const words = reader.text.words(page, done); if (words) done(words) })
    return whole(strokes.map((stroke) => stroke.t ?? (text ? wordsUnder(text, stroke) : '')).filter(Boolean))
  }
}
