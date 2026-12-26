import { ICON } from '../js/icons.js'
import { fetchForm, soon, tell } from './books.js'
import { isPages, itemOf, otherOf, pagesOf } from './forms.js'
import { samePlace } from './passage.js'
import * as place from './place.js'
import { asPages, follow, isOver, want } from './print.js'
import { host, wait } from './realm.js'
import * as store from './store.js'

const PRINT = 0.9
const PHASE_MS = 120
const FORMS = [['Text', itemOf], ['Original pages', pagesOf]]

let app = null
let wish = null

async function bring(to, say) {
  const item = host.item(itemOf(to))
  if (store.isCurrent(to, item)) return
  if (!isPages(to)) return fetchForm(item, say)
  const print = await follow(item.id, await want(item.id, true), isOver, { say: (share) => say(share * PRINT) })
  if (!place.bookOf(otherOf(to))) return
  if (print.state !== 'ready') throw Object.assign(new Error('The original pages could not be made.'), { words: true })
  await fetchForm(asPages(item, print), (share) => say(PRINT + (1 - PRINT) * share))
}

function lieAs(next) {
  const { reader } = app
  const { meta } = reader
  reader.meta = next
  reader.finishClose = (again) => {
    delete reader.finishClose
    reader.meta = meta
    reader.finishClose(again)
  }
}

function stayHere() {
  const { reader } = app
  reader.finger = reader.jumpLanded = null
  reader.syncFinger()
  reader.hold()
}

function letGo() {
  app.reader.held?.remove()
  app.reader.held = null
}

const spotIn = async (next, before) => place.wayBack(next, before) ?? samePlace(before, next, store.getFile)

async function change(to) {
  await soon(place.bringMarks(to))
  return place.alone(itemOf(to), () => place.alone(pagesOf(to), async () => {
    if (!place.bookOf(to)) return true
    if (!store.isHere(to)) return false
    await lay(to)
    return true
  }))
}

async function lay(to) {
  const { reader } = app
  const from = otherOf(to)
  const isOpen = () => reader.isOpen && reader.meta.id === from && reader.phase === 'reading'
  while (reader.isOpen && (reader.phase !== 'reading' || reader.fan || reader.drawing)) await wait(PHASE_MS)
  if (reader.isOpen && reader.meta.id === to) return
  const next = place.bookOf(to)
  if (isOpen()) stayHere()
  let moved = false
  try {
    const before = isOpen() ? reader.meta : place.bookOf(from)
    const spot = await spotIn(next, before)
    if (![from, to].every(place.bookOf)) return
    place.goOnIn(next, before, spot)
    await store.putBook(next)
    app.metas = app.metas.map((book) => (book.id === from ? next : book))
    moved = true
  } finally {
    if (!isOpen()) letGo()
    else {
      if (moved) lieAs(next)
      await reader.reopen()
      await store.marksRead()
    }
  }
  if (reader.isOpen && reader.meta.id !== to) app.libraryDirty = true
  if (!reader.isOpen) await app.loadLibrary(to)
}

const buttonsOf = (row) => [...row.querySelectorAll('[data-form]')]
const shown = () => (app.ui.panelMode === 'type' ? document.querySelector('#panel-body [data-forms]') : null)
const wishFor = (id) => (wish && itemOf(wish.to) === itemOf(id) ? wish : null)

function draw() {
  const row = shown()
  if (!row) return
  const wanted = wishFor(row.dataset.forms)
  for (const button of buttonsOf(row)) {
    const { form } = button.dataset
    button.setAttribute('aria-checked', String(form === (wanted?.to ?? row.dataset.forms)))
    if (form === wanted?.to) button.setAttribute('aria-busy', 'true')
    else button.removeAttribute('aria-busy')
    button.style.setProperty('--done', wanted?.share ?? 0)
  }
}

function redraw() {
  const { reader, ui } = app
  const row = shown()
  const now = reader.isOpen ? reader.meta : app.currentMeta()
  if (!row || row.dataset.forms === now?.id) return draw()
  const isFocused = row.contains(document.activeElement)
  ui.openType()
  if (isFocused) shown()?.querySelector('[aria-checked="true"]').focus()
}

async function choose(to, from) {
  if (to === (wishFor(from)?.to ?? from)) return
  if (to === from) {
    wish = null
    return draw()
  }
  const mine = (wish = { to, share: 0 })
  const isWanted = () => wish === mine && !!place.bookOf(from)
  draw()
  try {
    do await bring(to, (share) => { mine.share = share; draw() })
    while (isWanted() && !(await change(to)))
  } catch (failure) {
    console.warn('book', failure.message)
    if (isWanted()) tell(failure.words && failure.message)
  }
  if (wish === mine) wish = null
  if (!wish) redraw()
}

function onKey(event) {
  const { key, target, currentTarget } = event
  if (key === 'Escape') return
  event.stopPropagation()
  if (key.startsWith('Arrow')) buttonsOf(currentTarget).find((button) => button !== target).focus()
}

function offerForms(meta) {
  const item = host.item(itemOf(meta.id))
  const pane = document.querySelector('#panel-body [data-pane="now"]')
  if (!pane || !item || !isPages(meta.id) && !item.pages) return
  const row = document.createElement('section')
  row.innerHTML = `<div class="seg" role="radiogroup" aria-label="Layout" data-forms="${meta.id}">${FORMS.map(([name, idOf]) => `<button type="button" role="radio" data-ours data-form="${idOf(meta.id)}">${name}</button>`).join('')}</div>`
  row.firstChild.addEventListener('click', ({ target }) => { if (target.dataset.form) void choose(target.dataset.form, meta.id) })
  row.firstChild.addEventListener('keydown', onKey)
  pane.prepend(row)
  draw()
}

function linkToType(meta) {
  const turned = document.getElementById('d-rtl')?.closest('section')
  if (!turned || !isPages(meta.id)) return
  const row = document.createElement('section')
  row.innerHTML = `<button type="button" class="more" data-ours>${ICON.type}<span>Type</span>${ICON.right}</button>`
  row.firstChild.addEventListener('click', () => app.ui.openType(meta))
  turned.after(row)
}

export function connect(folio) {
  app = folio
  const { reader, ui } = app
  const [openType, openDetails, syncName] = ['openType', 'openDetails', 'syncName'].map((name) => ui[name].bind(ui))
  const reopen = reader.reopen.bind(reader)
  ui.openType = (meta = reader.isOpen ? reader.meta : app.currentMeta()) => {
    if (!meta) return
    if (isPages(meta.id)) {
      ui.type = null
      ui.openPanel('type', 'Type', '<div data-pane="now" data-alone></div>')
    } else openType(meta)
    if (ui.panelMode === 'type') offerForms(meta)
  }
  ui.openDetails = async (meta) => {
    await openDetails(meta)
    if (meta) linkToType(meta)
  }
  reader.reopen = () => {
    const lying = reopen()
    reader.updateBar()
    return lying
  }
  ui.syncName = () => {
    syncName()
    if (reader.isOpen && isPages(reader.meta.id)) document.getElementById('type-btn').hidden = false
  }
}
