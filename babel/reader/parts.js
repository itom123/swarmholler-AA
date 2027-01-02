const list = (text) => text.trim().split(/\s*\n\s*/)

export const PARTS = ['stage', 'lamp', 'library', 'bar', 'finder', 'tray', 'tray-mini', 'arrange-pop', 'light-pop', 'goto', 'picked', 'ink-pop', 'panel', 'flag-tip', 'toast', 'nib', 'fringe', 'tablet-slip', 'link-mark', 'name-card']

export const CONTROLS = list(`
  #rb-close
  #now-btn
  #find-btn
  #sort-btn
  #bar-name
  #rb-bookmark
  #rb-tablet
  #rb-translate
  #rb-xray
  #type-btn
  #details-btn
  #light-btn
  #settings-btn
  #find-prev
  #find-what
  #find-next
  #find-end
  #rb-back
  #rb-prev
  #rb-pages
  #rb-next
  #rb-pen
  #rb-pencil
  #rb-yellow
  #rb-pink
  #rb-strip
  #rb-eraser
  #rb-undo
  #rb-redo
  #rb-mag
  #tray-mini
  #lp-dark
  #goto-range
  #goto-num
  #goto-own
  #panel-close
  #flag-tip
  #f-q
  #f-books
  #f-new
  #f-shelf-name
  #f-shelf
  #f-new-shelf
  #f-section
  #ap-new-shelf
  #st-wear
  #st-through
  #d-rtl
  #ty-new
  #ty-own
  #ty-easy .switch
  #ty-more summary
  #f-finds .more
  #toast .btn
  [data-ours]
  [data-act="all"]
  [data-act="copy"]
  [data-act="copy-notes"]
  [data-act="create"]
  [data-act="delete"]
  [data-act="export"]
  [data-act="find"]
  [data-act="material-all"]
  [data-act="no"]
  [data-act="open"]
  [data-act="paper-lib"]
  [data-act="pe-reset"]
  [data-ask="remove"] .btn
  [data-act="select"]
  [data-ask="shelf"] .btn
  [data-act="type"]
  [data-act="yes"]
  [data-tab="app"]
  [data-tab="book"]
  [data-tab="contents"]
  [data-tab="help"]
  [data-tab="notes"]
  [data-tab="now"]
  [data-tab="pages"]
  [data-tab="reading"]
  [data-tab="then"]
  [data-add]
  [data-board]
  [data-clock]
  [data-cloth]
  [data-color]
  [data-cover]
  [data-down]
  [data-face]
  [data-find]
  [data-flag]
  [data-grade]
  [data-group]
  [data-id]
  [data-k]
  [data-light]
  [data-lines]
  [data-mark]
  [data-material]
  [data-min]
  [data-more]
  [data-order]
  [data-page]
  [data-ptype]
  [data-reset]
  [data-shelf]
  [data-side]
  [data-spine]
  [data-style]
  [data-tip]
  [data-up]
  [data-wall]
`)

const ANY = 'button, input, select, textarea, a, summary, [role="button"], [contenteditable]'
const ROWS = '.line, .card, li, label, details, section'
const FRAMES = 'body, header, nav, .cap, .pop, [data-pane], #panel-body'
const known = CONTROLS.join(',')

const isHeld = (part) => 'held' in part.dataset
const isAlone = (part, row) => row.tagName !== 'SECTION' || [...row.children].every((other) => other.contains(part) || isHeld(other) || /^H\d$/.test(other.tagName))

function holdBack(control) {
  let part = control
  for (let up = control.parentElement; up && !up.matches(FRAMES) && !up.querySelector(known); up = up.parentElement) if (up.matches(ROWS) && isAlone(part, up)) part = up
  part.dataset.held = ''
}

function look(node) {
  if (node.nodeType !== Node.ELEMENT_NODE) return
  if (node.parentElement === document.body && !PARTS.includes(node.id) && !node.classList.contains('held')) {
    node.dataset.held = ''
    return
  }
  for (const control of [node, ...node.querySelectorAll(ANY)]) if (control.matches(ANY) && !control.matches(known)) holdBack(control)
}

export function keepToOurs() {
  document.body.childNodes.forEach(look)
  new MutationObserver((changes) => {
    for (const { addedNodes } of changes) addedNodes.forEach(look)
  }).observe(document.body, { childList: true, subtree: true })
}
