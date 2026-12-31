import { fill, slider } from '../js/ui-common.js'

export const INKS = [['print', 'As printed', 'var(--fg)'], ['blue', 'Blue', '#1f3e7a'], ['green', 'Green', '#1c583e'], ['red', 'Red', '#8e2622']]

export const segment = (name, label, options) => `<div class="seg" role="radiogroup" aria-label="${label}" data-choice="${name}">${options.map(([value, words]) => `<button type="button" role="radio" data-ours data-value="${value}">${words}</button>`).join('')}</div>`
export const line = (name, words, inside = words) => `<div class="line"><span>${inside}</span><button type="button" class="switch" role="switch" data-ours data-switch="${name}" aria-label="${words}"></button></div>`
export const range = (how) => slider(how).replace('<input ', '<input data-ours ')
export const inks = () => `<div class="swatches" role="radiogroup" aria-label="Ink" data-choice="ink">${INKS.map(([value, name, colour]) => `<button type="button" class="dot" role="radio" data-ours data-value="${value}" aria-label="${name}" title="${name}" style="background:${colour}"></button>`).join('')}</div>`

export const tick = (box, isOn) => box?.setAttribute('aria-checked', String(!!isOn))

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

export function listen(body, { choose, flip, slide }) {
  for (const group of body.querySelectorAll('[data-choice]')) {
    group.addEventListener('click', ({ target }) => {
      const value = target.closest('[data-value]')?.dataset.value
      if (value) choose(group.dataset.choice, value)
    })
    group.addEventListener('keydown', onKey)
  }
  for (const input of body.querySelectorAll('input[data-k]')) {
    input.addEventListener('input', () => fill(input))
    input.addEventListener('change', () => slide(input.dataset.k, Number(input.value)))
  }
  for (const button of body.querySelectorAll('[data-switch]')) button.addEventListener('click', () => flip(button.dataset.switch))
}

export function drawChoices(body, choice) {
  for (const group of body.querySelectorAll('[data-choice]')) for (const option of group.querySelectorAll('[data-value]')) tick(option, option.dataset.value === choice[group.dataset.choice])
  for (const input of body.querySelectorAll('input[data-k]')) {
    if (document.activeElement !== input) input.value = choice[input.dataset.k]
    fill(input)
  }
}
