import { ICON, nameIt } from '../js/icons.js'
import { call } from './account.js'
import { itemOf } from './forms.js'
import { isAsked, piecesOf, plainLine } from './excerpt.js'
import { host } from './realm.js'

const PAUSE_MS = 250
const KEPT = 24
const SHOWN = 4
const FEW = 4
const IN_THE_PILE = 3
const NOTHING = { finds: [], isLine: false }

const element = (tag, name, words) => Object.assign(document.createElement(tag), name ? { className: name } : {}, words === undefined ? {} : { textContent: words })

export function connect(app) {
  const { reader, ui } = app
  const lent = host.own
  if (!lent) return
  let book = null
  let query = ''
  let timer = null
  let box = null
  let pile = null
  let dock = null
  let isWhole = false
  let isAside = false
  let found = null

  const isHere = (mine) => book === mine && reader.isOpen && reader.visit === mine.visit
  const hitsHere = () => reader.search?.hits.length ?? 0

  function dress() {
    document.getElementById('f-own')?.remove()
    document.querySelector('.dock')?.remove()
    box = pile = dock = null
    const finds = document.getElementById('f-finds')
    if (!finds || ui.panelMode !== 'book' || ui.searched !== reader || book?.visit !== reader.visit) return
    box = element('div')
    box.id = 'f-own'
    box.hidden = true
    finds.after(box)
    pile = element('button', 'btn')
    pile.id = 'f-pile'
    pile.type = 'button'
    pile.dataset.ours = ''
    pile.addEventListener('click', () => turnTo(!isAside))
    dock = element('div', 'dock')
    dock.hidden = true
    dock.append(pile)
    ui.panelBody.append(dock)
  }

  function turnTo(next) {
    isAside = next
    ui.panelBody.toggleAttribute('data-aside', isAside)
    ui.panelBody.scrollTop = 0
    isWhole ||= isAside
    if (found) fill()
    pilePictures()
  }

  function fill(from = 0) {
    const { cards } = found
    const most = isWhole || cards.length <= SHOWN + 1 ? cards.length : SHOWN
    box.replaceChildren(...[...box.children].slice(0, from), ...cards.slice(from, most).map(rowOf), ...(most < cards.length ? [moreRow(cards.length - most)] : []))
  }

  function ask(text) {
    const mine = book
    void call('GET', `/book-pages?${new URLSearchParams({ q: text, but: mine.item })}`).catch((failure) => {
      console.warn('own', failure.message)
      return NOTHING
    }).then((answer) => {
      mine.answers.set(text, answer)
      while (mine.answers.size > KEPT) mine.answers.delete(mine.answers.keys().next().value)
      if (isHere(mine) && query === text) draw()
    })
  }

  function follow() {
    if (!box?.isConnected) return
    const now = plainLine(reader.search?.q ?? '')
    if (now !== query) {
      query = now
      clearTimeout(timer)
      if (isAsked(query) && !book.answers.has(query)) timer = setTimeout(() => ask(query), PAUSE_MS)
    }
    draw()
  }

  function sleeveOf(id) {
    const at = element('span', 'sleeve')
    at.append(lent.picture(id))
    return at
  }

  function rowOf(card) {
    const at = element('button', 'volume')
    at.type = 'button'
    at.dataset.ours = ''
    const words = element('span', 'w')
    const line = element('span', 'says')
    line.append(...piecesOf(card.line).map(([text, isMarked]) => element(isMarked ? 'b' : 'span', '', text)))
    words.append(element('cite', '', card.title), ...(card.by ? [element('small', '', card.by)] : []), line)
    at.append(sleeveOf(card.id), words)
    at.addEventListener('click', () => lent.open(card.find, found.isLine))
    return at
  }

  function moreRow(rest) {
    const at = element('button', 'btn onward')
    at.type = 'button'
    at.dataset.ours = ''
    at.innerHTML = ICON.down
    nameIt(at, `${rest} more`)
    at.addEventListener('click', () => {
      isWhole = true
      fill(SHOWN)
      box.children[SHOWN].focus({ preventScroll: true })
    })
    return at
  }

  function draw() {
    if (!box?.isConnected) return
    const answer = isAsked(query) ? book.answers.get(query) : NOTHING
    if (answer && answer !== found?.answer) {
      isWhole = isAside
      found = { answer, isLine: answer.isLine, cards: lent.cards(answer.finds, book.item) }
      fill()
      box.hidden = !found.cards.length
    }
    if (isAside && (!found?.cards.length || hitsHere() <= FEW)) turnTo(false)
    pilePictures()
  }

  function pilePictures() {
    const cards = found?.cards ?? []
    const hits = hitsHere()
    dock.hidden = !cards.length || hits <= FEW
    if (dock.hidden) return
    const ids = isAside ? [book.item] : cards.slice(0, IN_THE_PILE).map(({ id }) => id)
    const count = isAside ? hits : cards.length
    const sign = `${ids.join()} ${count}`
    if (pile.dataset.sign === sign) return
    pile.dataset.sign = sign
    const sleeves = element('span', 'sleeves')
    sleeves.append(...ids.map(sleeveOf))
    pile.replaceChildren(sleeves, element('span', 'n', String(count)))
    nameIt(pile, isAside ? `${count} in this book` : `In ${count} of your other books`)
  }

  const [openBook, showFinds, closePanel, readText] = [ui.openBook.bind(ui), ui.showFinds.bind(ui), ui.closePanel.bind(ui), reader.readText.bind(reader)]
  reader.readText = (doc) => {
    readText(doc)
    clearTimeout(timer)
    query = ''
    found = null
    book = { visit: reader.visit, item: itemOf(reader.meta.id), answers: new Map() }
    dress()
    follow()
  }
  ui.openBook = (...how) => {
    openBook(...how)
    query = ''
    found = null
    isAside = false
    dress()
    follow()
  }
  ui.showFinds = (...how) => {
    showFinds(...how)
    follow()
  }
  ui.closePanel = (...how) => {
    closePanel(...how)
    clearTimeout(timer)
    box = pile = dock = null
  }
  app.own = { has: (id) => !!found?.cards.some((card) => card.id === id) }
}
