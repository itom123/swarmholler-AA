import { ICON } from '../js/icons.js'
import { levels, wayBack } from './deeper.js'

const ORDER = ['library', 'cover', 'paper', 'type']

let ui = null

function wayTo({ name, icon, value = '' }) {
  const row = Object.assign(document.createElement('button'), { type: 'button', className: 'way', innerHTML: `${icon}<span>${name}</span>${value}${ICON.right}` })
  row.dataset.ours = ''
  return row
}

const sectionOf = (body, inside) => body.querySelector(inside)?.closest('section') ?? null

function build(body, pane, meta) {
  const nest = levels(meta.id)
  const ways = Object.assign(document.createElement('div'), { className: 'card ways' })
  const cover = wayTo({ name: 'Cover and binding', icon: ICON.book, value: '<i class="cloth"></i>' })
  const paper = wayTo({ name: 'Paper', icon: ICON.file, value: '<span class="n"></span>' })
  cover.dataset.way = 'cover'
  paper.dataset.way = 'paper'
  const coverParts = ['#d-covers', '.cloths', '.kinds', '#d-rtl'].map((inside) => sectionOf(pane, inside)).filter(Boolean)
  const paperPart = sectionOf(pane, '#pe-book')
  paperPart?.querySelector('h3')?.remove()
  cover.addEventListener('click', nest.add({ name: 'Cover and binding', parts: coverParts }))
  if (paperPart) paper.addEventListener('click', nest.add({ name: 'Paper', parts: [paperPart] }))
  ways.append(cover, ...(paperPart ? [paper] : []))
  const section = document.createElement('section')
  section.append(ways)
  pane.prepend(section)
  return ways
}

function gather(body, ways, meta) {
  for (const row of body.querySelectorAll(':is([data-pane="book"], [data-level]) > section > .more')) {
    const section = row.parentElement
    const isType = row.dataset.act === 'type' || row.textContent.trim() === 'Type'
    row.classList.replace('more', 'way')
    row.dataset.way = isType ? 'type' : 'library'
    if (isType) row.addEventListener('click', () => { if (ui.panelMode === 'type') wayBack(() => ui.openDetails(meta)) })
    ways.append(row)
    if (!section.childElementCount) section.remove()
  }
  const rows = [...ways.children].sort((one, other) => ORDER.indexOf(one.dataset.way) - ORDER.indexOf(other.dataset.way))
  if (rows.some((row, k) => row !== ways.children[k])) ways.append(...rows)
}

function tell(body, ways) {
  const cloth = body.querySelector('.cloths [aria-checked="true"]')?.style.getPropertyValue('--c')
  ways.querySelector('.cloth').style.setProperty('--c', cloth || 'transparent')
  const paper = body.querySelector('#pe-book [aria-checked="true"]')
  const value = ways.querySelector('[data-way="paper"] .n')
  if (value) value.textContent = paper?.textContent.trim() || paper?.getAttribute('aria-label') || ''
}

function arrange(meta) {
  const body = document.getElementById('panel-body')
  const pane = body.querySelector('[data-pane="book"]')
  if (!meta || ui.panelMode !== 'details' || !pane) return
  const ways = pane.querySelector('.ways') ?? build(body, pane, meta)
  gather(body, ways, meta)
  tell(body, ways)
  if (body.isTold) return
  body.isTold = true
  const watch = new MutationObserver(() => {
    const now = body.querySelector('.ways')
    if (ui.panelMode === 'details' && now) return tell(body, now)
    watch.disconnect()
    body.isTold = false
  })
  watch.observe(body, { subtree: true, attributes: true, attributeFilter: ['aria-checked'] })
}

export function connect(app) {
  ui = app.ui
  const openDetails = ui.openDetails.bind(ui)
  ui.openDetails = async (meta) => {
    const done = openDetails(meta)
    arrange(meta)
    await done
    arrange(meta)
  }
}
