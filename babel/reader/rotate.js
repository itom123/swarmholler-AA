const SIDES = ['top', 'right', 'bottom', 'left']
const SETTLED_MS = 250
const LOOKS_AGAIN_S = 0.3
const MOST_SHARP = 2

export function keepClear() {
  const edge = getComputedStyle(window.parent.document.documentElement)
  for (const side of SIDES) document.documentElement.style.setProperty(`--safe-${side}`, edge.getPropertyValue(`--safe-${side}`) || '0px')
}

const sharpest = () => Math.min(window.devicePixelRatio || 1, MOST_SHARP)
const screenNow = () => [window.innerWidth, window.innerHeight, sharpest(), ...SIDES.map((side) => document.documentElement.style.getPropertyValue(`--safe-${side}`))].join(' ')

export function connect(app) {
  const { reader, renderer } = app
  const resize = app.resize.bind(app)
  const prefetchSpread = reader.prefetchSpread.bind(reader)
  const isReading = () => reader.active && reader.phase === 'reading'
  let known = screenNow()
  let isResizing = false
  let timer = 0

  function land(spot) {
    if (!isReading()) return
    if (spot) reader.toSpot(spot, true)
    reader.zoom = reader.zoomTarget
    reader.pan.copy(reader.panTarget)
    for (const speed of [reader.zoomV, reader.panVX, reader.panVY]) speed.v = 0
    reader.applyPose(reader.readPose(reader.poses.c))
    reader.zoomSettleAt = app.clock + LOOKS_AGAIN_S
    if (reader.picked || reader.lit) app.ui.placePicked()
    app.invalidate()
  }

  function settle() {
    keepClear()
    if (screenNow() !== known) app.resize()
    else if (isReading()) prefetchSpread(reader.s, 1)
  }

  reader.prefetchSpread = (...how) => { if (!isResizing) prefetchSpread(...how) }

  app.resize = () => {
    keepClear()
    const screen = screenNow()
    if (screen === known && renderer.getPixelRatio() === sharpest()) return
    const spot = isReading() && reader.zoomed ? reader.spot() : null
    known = screen
    isResizing = true
    try { resize() } finally { isResizing = false }
    land(spot)
    clearTimeout(timer)
    timer = setTimeout(settle, SETTLED_MS)
  }
}
