import { ICON } from '../js/icons.js'

const BACK = 'Back'

let ui = null
let back = null
let last = null
let goBack = null

const panel = () => document.getElementById('panel')
const bodyOf = () => document.getElementById('panel-body')

function show(isOn, act = null) {
  goBack = act
  back.hidden = !isOn
  panel().toggleAttribute('data-deep', isOn)
}

export function wayBack(act) {
  show(true, act)
}

export function levels(of) {
  const body = bodyOf()
  const mode = ui.panelMode
  const rest = []

  function close() {
    last = null
    const { level, name, isBare, scroll } = body.deep ?? {}
    if (!level) return
    body.deep = null
    level.hidden = true
    for (const part of rest.splice(0)) delete part.dataset.away
    panel().toggleAttribute('data-bare', isBare)
    document.getElementById('panel-name').textContent = name
    body.scrollTop = scroll
    show(false)
  }

  function open(level, name, isAgain) {
    const title = document.getElementById('panel-name')
    body.deep = { level, name: title.textContent, isBare: panel().hasAttribute('data-bare'), scroll: body.scrollTop }
    for (const part of body.children) if (part !== level && !('level' in part.dataset)) { part.dataset.away = ''; rest.push(part) }
    level.hidden = false
    panel().removeAttribute('data-bare')
    title.textContent = name
    last = { mode, of, name }
    show(true, close)
    if (!isAgain) body.scrollTop = 0
    if (ui.app.tabbing) back.focus({ preventScroll: true })
  }

  return {
    add({ name, parts, opened = () => {} }) {
      const level = document.createElement('div')
      level.dataset.level = ''
      level.hidden = true
      level.append(...parts)
      body.append(level)
      let isNew = true
      const go = (isAgain = false) => {
        open(level, name, isAgain)
        opened(level, isNew)
        isNew = false
      }
      if (last && last.mode === mode && last.of === of && last.name === name) go(true)
      return () => go()
    },
  }
}

export function connect(app) {
  ui = app.ui
  back = Object.assign(document.createElement('button'), { type: 'button', id: 'panel-back', className: 'ib', innerHTML: ICON.left, hidden: true })
  back.dataset.ours = ''
  back.setAttribute('aria-label', BACK)
  back.addEventListener('click', () => goBack?.())
  document.getElementById('panel-name').before(back)
  const openPanel = ui.openPanel.bind(ui)
  ui.openPanel = (mode, ...how) => {
    if (last && (last.mode !== mode || panel().hidden)) last = null
    bodyOf().deep = null
    show(false)
    return openPanel(mode, ...how)
  }
  const closePanel = ui.closePanel.bind(ui)
  ui.closePanel = () => {
    last = null
    bodyOf().deep = null
    show(false)
    closePanel()
  }
}
