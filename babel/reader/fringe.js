import { chanceOf } from './sheets.js'
import { TALL } from './film.js'
import { touch } from './strips.js'

const PEEKS = { here: 12, near: 9, far: 7 }
const NEAR = 12
const [LEAST, EASY, SPARE] = [3, 24, 0.6]
const ROOM = { top: 58, foot: 64 }
const REACH = 30
const ASIDE = { px: 12, more: 1.2 }
const TAP_MS = 250

const clamp = (value, low, high) => Math.min(high, Math.max(low, value))

export function spread(tabs, { top, foot, high }) {
  const gap = clamp((SPARE * (foot - top)) / Math.max(1, tabs.length), LEAST, Math.min(EASY, high + 3))
  const taken = []
  const isFree = (y) => y >= top && y <= foot && taken.every((other) => Math.abs(other - y) >= gap - 0.01)
  const put = ({ y }) => {
    const wanted = clamp(y, top, foot)
    const beside = taken.flatMap((other) => [other - gap, other + gap]).filter(isFree).sort((one, other) => Math.abs(one - wanted) - Math.abs(other - wanted))
    const found = isFree(wanted) ? wanted : beside[0] ?? wanted
    taken.push(found)
    return found
  }
  const placed = new Map([...tabs].sort((one, other) => other.isHere - one.isHere).map((tab) => [tab, put(tab)]))
  return tabs.map((tab) => ({ ...tab, y: placed.get(tab) })).sort((one, other) => one.y - other.y)
}

export function sidesOf(tabs, here) {
  const [before, after] = [[], []]
  for (const tab of tabs) {
    const isHere = tab.page === here
    ;((isHere ? tab.isFront : tab.page > here) ? after : before).push({ ...tab, isHere })
  }
  return [before, after].map((side) => side.sort((a, b) => b.v - a.v || a.page - b.page))
}

export const nearest = (list, y) => list.reduce((best, one) => (!best || Math.abs(one.y - y) < Math.abs(best.y - y) ? one : best), null)

export function connect(app) {
  const { reader } = app
  const edge = document.createElement('div')
  edge.id = 'fringe'
  edge.hidden = true
  document.body.append(edge)
  let drawn = []
  let known = null
  let seen = ''
  let held = null

  const isWanted = () => reader.isOpen && reader.phase === 'reading' && reader.solo && !reader.zoomed && !reader.tool && !reader.isLooking && !reader.fan && !reader.aside

  function place(tabs) {
    const { rest, d } = reader
    const page = reader.pageAt(reader.side, rest.z)
    const unit = reader.worldPerPx(rest.z)
    const middle = app.height / 2 - (page.y - rest.y) / unit
    const high = TALL * page.cm
    const room = { top: ROOM.top + high / 2, foot: app.height - ROOM.foot - high / 2, high }
    drawn = sidesOf(tabs, reader.pageHere()).flatMap((list, side) => {
      const placed = spread(list.map((tab) => ({ ...tab, y: middle + (0.5 - tab.v) * d.Hp * page.cm })), room)
      return placed.map((tab, k) => ({ ...tab, side, room: Math.min((placed[k + 1]?.y ?? Infinity) - tab.y, tab.y - (placed[k - 1]?.y ?? -Infinity)) }))
    })
    edge.replaceChildren(...drawn.map((tab) => {
      const { key, side, y, tone, isHere, name, label, page: n } = tab
      const button = Object.assign(document.createElement('button'), { type: 'button', className: side ? 'after' : 'before' })
      button.dataset.ours = 'note'
      button.dataset.key = key
      button.setAttribute('aria-label', `${name || 'Sticky note'}, page ${label}`)
      const out = (isHere ? PEEKS.here : Math.abs(n - reader.pageHere()) <= NEAR ? PEEKS.near : PEEKS.far) + 2 * chanceOf(key)[0]
      for (const [what, value] of Object.entries({ tone, y: `${(y - high / 2).toFixed(1)}px`, high: `${high.toFixed(1)}px`, out: `${out.toFixed(1)}px`, pad: `${clamp((Math.min(tab.room, 48) - high) / 2, 0, 14).toFixed(1)}px` })) button.style.setProperty(`--${what}`, value)
      return button
    }))
  }

  function follow() {
    const tabs = isWanted() ? reader.filmTabs() : []
    const isShown = tabs.length > 0
    if (edge.hidden === isShown) edge.hidden = !isShown
    if (!isShown) {
      if (held) letGo(false)
      return
    }
    const { rest } = reader
    const now = [reader.pageHere(), rest.x, rest.y, rest.z, app.width, app.height].join(' ')
    if (now === seen && tabs === known) return
    seen = now
    known = tabs
    place(tabs)
  }

  const buttonOf = (key) => edge.querySelector(`[data-key="${key}"]`)

  function raise(tab) {
    if (held.tab?.key === tab.key) return
    buttonOf(held.tab?.key)?.removeAttribute('data-up')
    held.tab = tab
    buttonOf(tab.key)?.setAttribute('data-up', '')
    app.clearPeek()
    app.flagTap({ entry: reader.entry, flag: tab }, 'reader')
    touch()
  }

  function go(tab) {
    if (tab.isHere) return
    app.clearPeek()
    reader.goToPage(tab.page)
  }

  function letGo(isMeant) {
    const { tab } = held
    buttonOf(tab?.key)?.removeAttribute('data-up')
    held = null
    if (!tab) return
    if (isMeant) go(tab)
    else app.clearPeek()
  }

  edge.addEventListener('pointerdown', (event) => {
    const button = event.target.closest('button')
    if (!button || held || event.button) return
    event.preventDefault()
    const tab = drawn.find(({ key }) => key === button.dataset.key)
    const isOpen = app.peek?.flag.key === tab.key
    edge.setPointerCapture(event.pointerId)
    held = { id: event.pointerId, first: event, side: tab.side, tab: null, isPassed: false, isOpen, at: event.timeStamp }
    raise(tab)
  })

  edge.addEventListener('pointermove', (event) => {
    if (event.pointerId !== held?.id) return
    const { first } = held
    const [x, y] = [event.clientX - first.clientX, event.clientY - first.clientY]
    if (held.isPassed) return reader.pointerMove(event)
    if (!held.isSliding && Math.abs(x) > ASIDE.px && Math.abs(x) > ASIDE.more * Math.abs(y)) {
      buttonOf(held.tab.key)?.removeAttribute('data-up')
      app.clearPeek()
      held.isPassed = true
      reader.pointerDown(first)
      return reader.pointerMove(event)
    }
    if (Math.abs(y) > ASIDE.px) held.isSliding = true
    if (held.isSliding) raise(nearest(drawn.filter(({ side }) => side === held.side), event.clientY))
  })

  for (const type of ['pointerup', 'pointercancel']) {
    edge.addEventListener(type, (event) => {
      if (event.pointerId !== held?.id) return
      if (held.isPassed) {
        held = null
        return reader.pointerUp(event)
      }
      const isShut = held.isOpen && held.tab.isHere && event.timeStamp - held.at < TAP_MS
      letGo(type === 'pointerup')
      if (isShut) app.clearPeek()
    })
  }

  edge.addEventListener('click', ({ detail, target }) => {
    const key = !detail && target.closest('button')?.dataset.key
    const tab = key && drawn.find((one) => one.key === key)
    if (!tab) return
    if (tab.isHere) app.flagTap({ entry: reader.entry, flag: tab }, 'reader')
    else go(tab)
  })

  const flagBox = reader.flagBox.bind(reader)
  reader.flagBox = (key) => {
    const tab = !edge.hidden && !app.peek?.flag.spot && drawn.find((one) => one.key === key)
    if (!tab) return flagBox(key)
    const [l, r] = tab.side ? [app.width - REACH, app.width] : [0, REACH]
    return { l, r, t: tab.y - 12, b: tab.y + 12 }
  }

  const update = reader.updateMarkers.bind(reader)
  reader.updateMarkers = (...how) => {
    const isBusy = update(...how)
    follow()
    return isBusy
  }
  const close = reader.disposeMarkers.bind(reader)
  reader.disposeMarkers = () => {
    edge.hidden = true
    edge.replaceChildren()
    drawn = []
    known = null
    seen = ''
    held = null
    close()
  }
}
