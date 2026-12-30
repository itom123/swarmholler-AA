const SLOW_MS = 25
const PAUSE_MS = 200
const WEIGHT = 0.08
const STRAINED = 0.5
const LIGHTER = 0.7
const LEAST_SHARP = 1.5
const MOST_SHARP = 2
const STILL = 0.02

export function connect(app) {
  if (!app.isTouch) return
  const { reader, renderer } = app
  const draw = app.draw.bind(app)
  const computeTexHeight = reader.computeTexHeight.bind(reader)
  let visit = null
  let strain = 0
  let isSlow = false
  let last = -Infinity

  const sharpest = () => Math.min(window.devicePixelRatio || 1, MOST_SHARP)
  const sharpen = (ratio) => { if (renderer.getPixelRatio() !== ratio) renderer.setPixelRatio(ratio) }
  const isMoving = () => reader.active && reader.phase === 'reading' && !reader.tool && (reader.flights.length > 0 || !!reader.fan || reader.nearing || reader.pan.distanceTo(reader.panTarget) > STILL)

  function measure() {
    const now = performance.now()
    const gap = now - last
    last = now
    if (gap > PAUSE_MS) return
    strain += ((gap > SLOW_MS ? 1 : 0) - strain) * WEIGHT
    isSlow ||= strain > STRAINED
  }

  reader.computeTexHeight = () => {
    sharpen(sharpest())
    computeTexHeight()
  }

  app.draw = () => {
    if (visit !== reader.visit) {
      visit = reader.visit
      strain = 0
      isSlow = false
    }
    const moves = isMoving()
    if (moves) measure()
    else last = -Infinity
    const full = sharpest()
    sharpen(isSlow && moves && full >= LEAST_SHARP ? full * LIGHTER : full)
    draw()
  }
}
