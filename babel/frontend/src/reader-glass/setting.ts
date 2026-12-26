const PARTS = ['bar', 'finder', 'tray', 'tray-mini', 'arrange-pop', 'light-pop', 'goto', 'picked', 'ink-pop', 'panel', 'flag-tip', 'toast']
const OPENERS: Record<string, string> = { 'arrange-pop': '#sort-btn', 'light-pop': '#light-btn', goto: '#rb-pages', 'ink-pop': '.tray-tools [aria-expanded="true"]', panel: '#bar [aria-pressed="true"]:not(#rb-bookmark)' }

const parts = () => PARTS.map((id) => document.getElementById(id)).filter((part) => part !== null)
const open = new WeakSet<HTMLElement>()

export function shade() {
  const { theme, night } = document.body.dataset
  const tone = theme === 'light' && night === undefined ? 'light' : 'dark'
  for (const part of parts()) {
    part.dataset.glassSkip = ''
    if (part.dataset.theme !== tone) part.dataset.theme = tone
  }
}

function comeFrom(part: HTMLElement, opener: HTMLElement) {
  const { offsetLeft, offsetTop, offsetWidth, offsetHeight } = part
  const box = opener.getBoundingClientRect()
  const x = box.left + box.width / 2 - offsetLeft
  const y = box.top + box.height / 2 - offsetTop
  part.style.setProperty('--from-x', `${Math.round(Math.min(offsetWidth, Math.max(0, x)))}px`)
  part.style.setProperty('--from-y', `${Math.round(Math.min(offsetHeight, Math.max(0, y)))}px`)
}

export function openFromButtons() {
  for (const [id, selector] of Object.entries(OPENERS)) {
    const part = document.getElementById(id)
    if (!part || part.hidden) {
      if (part) open.delete(part)
      continue
    }
    if (open.has(part)) continue
    open.add(part)
    const opener = document.querySelector<HTMLElement>(selector)
    if (opener) comeFrom(part, opener)
  }
}
