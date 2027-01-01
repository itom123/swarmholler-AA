import { ICON } from '../js/icons.js'
import { isEast } from './fit.js'
import { show } from './published.js'
import { drawChoices, inks, line, listen, range, segment, tick } from './knobs.js'
import { sameTongue, translation } from './translate.js'

const MODE = 'translation'
const FACES = [['auto', 'Auto'], ['serif', 'Serif'], ['sans', 'Sans'], ['kai', 'Kai']]
const PARTS = [['heads', 'Headings'], ['notes', 'Notes'], ['captions', 'Captions and contents']]
const NAMES = { en: 'English', fr: 'Français', de: 'Deutsch', es: 'Español', it: 'Italiano', pt: 'Português', nl: 'Nederlands', la: 'Latina', sv: 'Svenska', da: 'Dansk', pl: 'Polski', zh: '中文', ja: '日本語', ko: '한국어', ru: 'Русский', el: 'Ελληνικά', ar: 'العربية', he: 'עברית', hi: 'हिन्दी', th: 'ไทย' }

const MOST_DOTS = 6

let asked = null
let askedFrom = null

const shown = () => (translation.app?.ui.panelMode === MODE ? document.getElementById('panel-body') : null)
const nameOf = (id) => translation.said.languages.find((one) => one.id === id)?.own ?? id
const usedBy = (book) => book.used ?? []
const leftOf = (book) => book.left ?? translation.said.changes

function draw() {
  const body = shown()
  if (!body) return
  const { choice, said } = translation
  const book = translation.bookChoice()
  const tongue = translation.tongue()
  const to = translation.target()
  if (askedFrom !== to) asked = null
  askedFrom = to
  const wished = asked ?? to ?? choice.pairs[tongue] ?? ''
  tick(body.querySelector('[data-switch="on"]'), translation.isWanted())
  body.querySelector('[data-switch="on"]').disabled = !to || sameTongue(to, tongue)
  const from = body.querySelector('.from')
  from.textContent = NAMES[tongue] ?? ''
  from.lang = tongue ?? ''
  const select = body.querySelector('select')
  if (document.activeElement !== select || !asked) select.value = wished
  for (const option of select.options) option.disabled = !option.value || sameTongue(option.value, tongue) || !leftOf(book) && !!to && !usedBy(book).includes(option.value)
  body.querySelector('.left').innerHTML = Array.from({ length: Math.min(MOST_DOTS, said.changes) }, (_, k) => `<i${k < leftOf(book) ? ' class="on"' : ''}></i>`).join('')
  body.querySelector('.left').setAttribute('aria-label', `${leftOf(book)} of ${said.changes} language changes left for this book`)
  body.querySelector('.left').hidden = !to
  const sure = body.querySelector('[data-part="sure"]')
  const isAsking = !!wished && wished !== to && !usedBy(book).includes(wished)
  sure.hidden = !isAsking || sameTongue(wished, tongue)
  if (isAsking) {
    const after = leftOf(book) - 1
    sure.querySelector('p').textContent = !to ? '' : after ? `${after === 1 ? 'One change' : `${after} changes`} left after this one.` : 'This is the last change for this book.'
    sure.querySelector('p').hidden = !to
    sure.querySelector('[data-go]').textContent = `Translate into ${nameOf(wished)}`
    sure.querySelector('[data-stay]').hidden = !to
  }
  const isSet = !!to && !isAsking
  for (const part of body.querySelectorAll('[data-part="look"]')) part.hidden = !isSet
  show(body.querySelector('[data-part="published"]'), isSet)
  drawChoices(body, choice)
  for (const [name] of PARTS) tick(body.querySelector(`[data-switch="${name}"]`), choice[name] !== false)
  tick(body.querySelector('[data-switch="both"]'), choice.layout === 'both')
  const kai = body.querySelector('[data-value="kai"]')
  kai.hidden = !isEast(to ?? '') || to === 'ko'
  body.querySelector('[data-part="faint"]').hidden = choice.layout !== 'both'
  body.querySelector('[data-again]').hidden = !translation.isWanted()
}

async function go(to) {
  asked = null
  await translation.direct(to)
  draw()
}

function open() {
  const { app, said, choice } = translation
  if (!said?.enabled || !app.reader.isOpen) return
  asked = null
  askedFrom = translation.target()
  const body = app.ui.openPanel(MODE, 'Translation', `
    <section class="line"><span>Show translation</span><button type="button" class="switch" role="switch" data-ours data-switch="on" aria-label="Show translation"></button></section>
    <section class="direction"><span class="from"></span>${ICON.right}<div class="card"><select data-ours aria-label="Language"><option value="" disabled hidden>Language</option>${said.languages.map(({ id, own }) => `<option value="${id}" lang="${id}">${own}</option>`).join('')}</select></div><span class="left" role="img"></span></section>
    <section data-part="sure" hidden><p></p><div class="confirm"><button type="button" class="btn" data-ours data-stay>Cancel</button><button type="button" class="btn main" data-ours data-go></button></div></section>
    <section data-part="published" hidden></section>
    <section data-part="look">${segment('face', 'Typeface', FACES)}</section>
    <section data-part="look">${range({ k: 'size', min: 0.8, max: 1.3, step: 0.05, value: choice.size, name: 'Size', from: 'small', to: 'large' })}</section>
    <section data-part="look">${inks()}</section>
    <section data-part="look">${PARTS.map(([name, words]) => line(name, words)).join('')}</section>
    <section data-part="look">${line('both', 'Original between the lines')}<div data-part="faint">${range({ k: 'faint', min: 0.2, max: 1, step: 0.05, value: choice.faint, name: 'Strength of the original', from: 'dim', to: 'press' })}</div></section>
    <section data-part="look"><button type="button" class="btn" data-ours data-again>Translate again</button></section>`)
  body.querySelector('select').addEventListener('change', ({ target }) => {
    if (target.value === translation.target()) asked = null
    else if (usedBy(translation.bookChoice()).includes(target.value)) return void go(target.value)
    else asked = target.value
    draw()
  })
  body.querySelector('[data-go]').addEventListener('click', () => void go(body.querySelector('select').value))
  body.querySelector('[data-stay]').addEventListener('click', () => { asked = null; draw() })
  listen(body, {
    choose: (name, value) => { if (value !== translation.choice[name]) translation.change({ [name]: value }); draw() },
    slide: (name, value) => translation.change({ [name]: value }),
    flip: (name) => {
      if (name === 'on') translation.toggle()
      else if (name === 'both') translation.change({ layout: translation.choice.layout === 'both' ? 'place' : 'both' })
      else translation.change({ [name]: translation.choice[name] === false })
      draw()
    },
  })
  body.querySelector('[data-again]').addEventListener('click', () => translation.again())
  draw()
  if (!translation.tongue()) void translation.learnTheTongue().then(draw)
  if (!translation.target() && !translation.choice.pairs[translation.tongue()]) {
    asked = translation.suggested()
    draw()
  }
}

export function connect() {
  translation.open = open
  translation.listeners.add(draw)
}
