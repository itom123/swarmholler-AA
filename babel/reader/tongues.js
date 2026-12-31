import { ICON } from '../js/icons.js'
import { fill, slider } from '../js/ui-common.js'
import { isEast } from './fit.js'
import { ICON as SIGN, sameTongue, translation } from './translate.js'

const MODE = 'translation'
const LAYOUTS = [['place', 'In place'], ['both', 'Both']]
const FACES = [['auto', 'Auto'], ['serif', 'Serif'], ['sans', 'Sans'], ['kai', 'Kai']]
const INKS = [['print', 'As printed', 'var(--fg)'], ['blue', 'Blue', '#1f3e7a'], ['green', 'Green', '#1c583e'], ['red', 'Red', '#8e2622']]
const PARTS = [['heads', 'Headings'], ['notes', 'Notes'], ['captions', 'Captions and contents']]
const NAMES = { en: 'English', fr: 'French', de: 'German', es: 'Spanish', it: 'Italian', pt: 'Portuguese', nl: 'Dutch', la: 'Latin', sv: 'Swedish', da: 'Danish', pl: 'Polish', zh: 'Chinese', ja: 'Japanese', ko: 'Korean', ru: 'Russian', el: 'Greek', ar: 'Arabic', he: 'Hebrew', hi: 'Hindi', th: 'Thai' }

const segment = (name, label, options) => `<div class="seg" role="radiogroup" aria-label="${label}" data-choice="${name}">${options.map(([value, words]) => `<button type="button" role="radio" data-ours data-value="${value}">${words}</button>`).join('')}</div>`
const line = (name, words) => `<div class="line"><span>${words}</span><button type="button" class="switch" role="switch" data-ours data-switch="${name}" aria-label="${words}"></button></div>`
const range = (how) => slider(how).replace('<input ', '<input data-ours ')

const shown = () => (translation.app?.ui.panelMode === MODE ? document.getElementById('panel-body') : null)

function draw() {
  const body = shown()
  if (!body) return
  const { choice } = translation
  const tongue = translation.tongue()
  const isSame = sameTongue(translation.target(), tongue)
  const tick = (box, isOn) => box?.setAttribute('aria-checked', String(isOn))
  tick(body.querySelector('[data-switch="on"]'), translation.isWanted())
  body.querySelector('[data-switch="on"]').disabled = !translation.target() || isSame
  const select = body.querySelector('select')
  if (document.activeElement !== select) select.value = translation.target() ?? ''
  for (const group of body.querySelectorAll('[data-choice]')) for (const option of group.querySelectorAll('[data-value]')) tick(option, option.dataset.value === choice[group.dataset.choice])
  for (const [name] of PARTS) tick(body.querySelector(`[data-switch="${name}"]`), choice[name] !== false)
  for (const input of body.querySelectorAll('input[data-k]')) {
    if (document.activeElement !== input) input.value = choice[input.dataset.k]
    fill(input)
  }
  const kai = body.querySelector('[data-value="kai"]')
  kai.hidden = !isEast(translation.target() ?? '') || translation.target() === 'ko'
  body.querySelector('[data-part="faint"]').hidden = choice.layout !== 'both'
  const always = body.querySelector('[data-switch="always"]')
  always.closest('.line').hidden = !NAMES[tongue] || isSame
  if (NAMES[tongue]) {
    always.previousElementSibling.textContent = `All books in ${NAMES[tongue]}`
    always.setAttribute('aria-label', `All books in ${NAMES[tongue]}`)
  }
  tick(always, choice.always.includes(tongue))
  body.querySelector('[data-again]').hidden = !translation.isWanted()
}

function onKey(event) {
  const { key, target, currentTarget } = event
  if (key === 'Escape') return
  event.stopPropagation()
  const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[key]
  if (!step) return
  event.preventDefault()
  const options = [...currentTarget.querySelectorAll('[data-value]')].filter(({ hidden }) => !hidden)
  options.at((options.indexOf(target) + step) % options.length)?.focus()
}

function open() {
  const { app, said, choice } = translation
  if (!said?.enabled || !app.reader.isOpen) return
  const body = app.ui.openPanel(MODE, 'Translation', `
    <section class="line"><span>Show translation</span><button type="button" class="switch" role="switch" data-ours data-switch="on" aria-label="Show translation"></button></section>
    <section><div class="card"><select data-ours aria-label="Language"><option value="" disabled hidden>Language</option>${said.languages.map(({ id, own }) => `<option value="${id}" lang="${id}">${own}</option>`).join('')}</select></div></section>
    <section>${segment('layout', 'Layout', LAYOUTS)}</section>
    <section>${segment('face', 'Typeface', FACES)}</section>
    <section>${range({ k: 'size', min: 0.8, max: 1.3, step: 0.05, value: choice.size, name: 'Size', from: 'small', to: 'large' })}<div data-part="faint">${range({ k: 'faint', min: 0.2, max: 1, step: 0.05, value: choice.faint, name: 'Strength of the original', from: 'dim', to: 'press' })}</div></section>
    <section><div class="swatches" role="radiogroup" aria-label="Ink" data-choice="ink">${INKS.map(([value, name, colour]) => `<button type="button" class="dot" role="radio" data-ours data-value="${value}" aria-label="${name}" title="${name}" style="background:${colour}"></button>`).join('')}</div></section>
    <section>${PARTS.map(([name, words]) => line(name, words)).join('')}</section>
    <section>${line('always', 'All books in this language')}</section>
    <section><button type="button" class="btn" data-ours data-again>Translate again</button></section>`)
  body.querySelector('select').addEventListener('change', ({ target }) => {
    translation.change({ to: target.value })
    if (!translation.isWanted() && !sameTongue(target.value, translation.tongue())) translation.toggle(true)
    draw()
  })
  for (const group of body.querySelectorAll('[data-choice]')) {
    group.addEventListener('click', ({ target }) => {
      const value = target.closest('[data-value]')?.dataset.value
      if (value && value !== translation.choice[group.dataset.choice]) translation.change({ [group.dataset.choice]: value })
      draw()
    })
    group.addEventListener('keydown', onKey)
  }
  for (const input of body.querySelectorAll('input[data-k]')) {
    input.addEventListener('input', () => fill(input))
    input.addEventListener('change', () => translation.change({ [input.dataset.k]: Number(input.value) }))
  }
  for (const button of body.querySelectorAll('[data-switch]')) {
    button.addEventListener('click', () => {
      const { switch: name } = button.dataset
      if (name === 'on') translation.toggle()
      else if (name === 'always') {
        const tongue = translation.tongue()
        const { always } = translation.choice
        translation.change({ always: always.includes(tongue) ? always.filter((one) => one !== tongue) : [...always, tongue] })
      } else translation.change({ [name]: translation.choice[name] === false })
      draw()
    })
  }
  body.querySelector('[data-again]').addEventListener('click', () => translation.again())
  draw()
}

function linkFrom(meta) {
  if (!translation.isHere() || translation.app.reader.meta?.id !== meta.id) return
  const pane = document.querySelector('#panel-body [data-pane="book"]')
  const before = [...pane?.querySelectorAll('.more') ?? []].at(-1)?.closest('section') ?? document.getElementById('d-rtl')?.closest('section')
  if (!before) return
  const row = document.createElement('section')
  row.innerHTML = `<button type="button" class="more" data-ours>${SIGN}<span>Translation</span>${ICON.right}</button>`
  row.firstChild.addEventListener('click', open)
  before.after(row)
}

export function connect({ ui }) {
  translation.open = open
  translation.listeners.add(draw)
  const openDetails = ui.openDetails.bind(ui)
  ui.openDetails = async (meta) => {
    await openDetails(meta)
    if (meta && ui.panelMode === 'details') linkFrom(meta)
  }
}
