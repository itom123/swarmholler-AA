import { nameIt } from '../js/icons.js'

const PRESS_MS = 480
const TOLD = 'folio.signs.told'
const TOLD_MS = 6000
const TELL_AFTER_MS = 900

let hint = null

export function endHint() {
  if (!hint) return
  clearTimeout(hint.timer)
  hint.ui.hideToast()
  hint = null
}

export function sign({ id, icon, before, press, settings }) {
  const button = Object.assign(document.createElement('button'), { type: 'button', className: 'ib r', id, innerHTML: icon, hidden: true })
  button.dataset.sign = ''
  before.before(button)
  let held = null
  let isHeld = false
  const open = () => {
    isHeld = true
    endHint()
    settings()
  }
  button.addEventListener('pointerdown', () => {
    isHeld = false
    clearTimeout(held)
    held = setTimeout(open, PRESS_MS)
  })
  for (const name of ['pointerup', 'pointerleave', 'pointercancel']) button.addEventListener(name, () => clearTimeout(held))
  button.addEventListener('contextmenu', (event) => {
    event.preventDefault()
    clearTimeout(held)
    if (!isHeld) open()
  })
  button.addEventListener('click', ({ detail }) => {
    const isAfterHold = isHeld && detail > 0
    isHeld = false
    if (!isAfterHold) press()
  })
  return {
    button,
    show({ isHidden, isOn, isBusy, name }) {
      button.hidden = isHidden
      button.setAttribute('aria-pressed', String(isOn))
      nameIt(button, name)
      if (isBusy) button.setAttribute('aria-busy', 'true')
      else button.removeAttribute('aria-busy')
    },
  }
}

export function tellOnce(ui) {
  try {
    if (localStorage.getItem(TOLD)) return
    localStorage.setItem(TOLD, '1')
  } catch { return }
  const words = matchMedia('(hover: hover)').matches ? 'Right-click the icon for its settings.' : 'Hold the icon for its settings.'
  const tell = () => {
    if (!document.getElementById('panel').hidden || !document.getElementById('name-card').hidden) hint.timer = setTimeout(tell, TELL_AFTER_MS)
    else {
      ui.toast(words, TOLD_MS)
      hint.timer = setTimeout(() => { hint = null }, TOLD_MS)
    }
  }
  hint = { ui, timer: setTimeout(tell, TELL_AFTER_MS) }
}
