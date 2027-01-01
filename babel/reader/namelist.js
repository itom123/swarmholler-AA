import { ICON } from '../js/icons.js'
import { levels } from './deeper.js'
import { doors } from './doors.js'
import { drawChoices, inks, line, listen, segment, tick } from './knobs.js'
import { lineOf } from './nameline.js'
import { KINDS, xray } from './xray.js'

const MODE = 'xray'
const MENTIONS = [['first', 'Once a page'], ['all', 'Every time']]
const MANY = 12

const shown = () => (xray.app?.ui.panelMode === MODE ? document.getElementById('panel-body') : null)
const met = () => {
  const { kinds, ahead } = xray.choice()
  const upTo = ahead ? 1 : xray.shareHere()
  return xray.items().filter(({ kind, first }) => kinds.includes(kind) && (first ?? 0) <= upTo)
}
let isListOpen = false
let drawn = ''

function draw() {
  const body = shown()
  if (!body) return
  const choice = xray.choice()
  const count = met().length
  tick(body.querySelector('[data-switch="on"]'), xray.isOn())
  for (const [kind] of KINDS) tick(body.querySelector(`[data-switch="${kind}"]`), choice.kinds.includes(kind))
  tick(body.querySelector('[data-switch="ahead"]'), choice.ahead)
  drawChoices(body, choice)
  body.dataset.ink = choice.ink
  for (const part of body.querySelectorAll('[data-part="look"]')) part.hidden = !xray.isOn()
  const book = xray.book()
  const way = body.querySelector('.way')
  way.disabled = !count
  way.querySelector('.n').textContent = count || ''
  const meter = body.querySelector('.reading')
  meter.hidden = !xray.isOn() || !book || book.isWhole
  meter.style.setProperty('--done', book?.share ?? 0)
  if (isListOpen) fillList(body.querySelector('[data-list]'))
}

function fillList(list) {
  const isSaid = xray.isSaid()
  const items = met()
  const wanted = list.parentElement.querySelector('input').value.trim().toLowerCase()
  const { version, to } = xray.book() ?? {}
  const now = [version, doors.version, to, isSaid, wanted, items.map(({ id }) => id).join()].join('|')
  if (now === drawn && list.childElementCount) return
  drawn = now
  const rows = items.map((item) => ({ item, name: isSaid && item.said ? item.said.name : item.name, first: item.name, is: isSaid && item.said?.is || item.is })).filter(({ name, first }) => !wanted || name.toLowerCase().includes(wanted) || first.toLowerCase().includes(wanted))
  list.replaceChildren(...KINDS.flatMap(([kind]) => {
    const own = rows.filter(({ item }) => item.kind === kind)
    return own.map(({ item, name, is }, k) => {
      const row = document.createElement('li')
      if (!k) row.dataset.first = ''
      const button = Object.assign(document.createElement('button'), { type: 'button' })
      button.dataset.ours = ''
      const words = document.createElement('span')
      words.className = 'w'
      const head = Object.assign(document.createElement('b'), { textContent: name })
      head.dataset.line = lineOf(kind)
      words.append(head, Object.assign(document.createElement('span'), { textContent: is }))
      words.lang = isSaid ? xray.direction() : xray.tongue() ?? ''
      const spines = doors.spinesOf(item)
      button.append(words, ...(spines ? [spines] : []))
      button.addEventListener('click', () => { const box = button.getBoundingClientRect(); xray.show(item.id, [box.left, box.top + box.height / 2]) })
      row.append(button)
      return row
    })
  }))
}

function open() {
  const { app } = xray
  if (!app.reader.isOpen || !xray.book()) return
  isListOpen = false
  drawn = ''
  const body = app.ui.openPanel(MODE, 'X-ray', `
    <section class="line"><span>Show X-ray</span><button type="button" class="switch" role="switch" data-ours data-switch="on" aria-label="Show X-ray"></button></section>
    <section data-part="look"><div class="card ways"><button type="button" class="way" data-ours>${ICON.index}<span>All names</span><span class="n"></span>${ICON.right}</button></div><i class="reading" role="progressbar" aria-label="Reading the book" hidden></i></section>
    <section data-part="look">${KINDS.map(([kind, words]) => line(kind, words, `<b data-line="${lineOf(kind)}">${words}</b>`)).join('')}</section>
    <section data-part="look">${segment('mentions', 'Marks', MENTIONS)}</section>
    <section data-part="look">${inks()}</section>
    <section data-part="look">${line('ahead', 'Show what comes later')}</section>`)
  listen(body, {
    choose: (name, value) => { if (value !== xray.choice()[name]) xray.change({ [name]: value }); draw() },
    flip: (name) => {
      const { kinds, ahead } = xray.choice()
      if (name === 'on') xray.press()
      else if (name === 'ahead') xray.change({ ahead: !ahead })
      else xray.change({ kinds: kinds.includes(name) ? kinds.filter((one) => one !== name) : [...kinds, name] })
      draw()
    },
  })
  const find = Object.assign(document.createElement('label'), { className: 'find', innerHTML: `${ICON.loupe}<input type="search" data-ours aria-label="Find a name" autocomplete="off" enterkeyhint="search">` })
  const list = Object.assign(document.createElement('ul'), { className: 'rows names' })
  list.dataset.list = ''
  find.querySelector('input').addEventListener('input', () => fillList(list))
  const into = levels(xray.book().item).add({ name: 'Names', parts: [find, list], opened: () => { isListOpen = true; find.hidden = met().length < MANY; fillList(list) } })
  body.querySelector('.way').addEventListener('click', into)
  draw()
}

export function connect() {
  xray.open = open
  xray.listeners.add(draw)
}
