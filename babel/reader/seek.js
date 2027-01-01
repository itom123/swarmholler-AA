import { openingsOf } from './excerpt.js'

const SEEK_MS = 160
const MANY = 200
const A_PAGE = 1e6

const way = (a, b) => Math.abs((a.n - b.n) * A_PAGE + a.a - b.a)
const nearest = (hits, spot) => hits.reduce((best, hit) => (!best || way(hit, spot) < way(best, spot) ? hit : best), null)

function spotOf(text, openings, page) {
  if (!page) return openings.map((words) => text.find(words, 1)[0])
  const spots = openings.map((words) => nearest(text.find(words, MANY), { n: page, a: 0 }))
  return text.ready ? spots : spots.map((spot) => (spot && Math.abs(spot.n - page) <= 1 ? spot : null))
}

export function seek({ reader, ui }, { line, words = '', at: page = 0 }) {
  const { visit, text } = reader
  if (!text) return
  const openings = openingsOf(line)
  let stop = () => {}
  if (ui.panelMode) ui.closePanel()
  const look = () => {
    if (!reader.isOpen || reader.visit !== visit) return stop()
    if (reader.phase !== 'reading') return void setTimeout(look, SEEK_MS)
    if (!text.ready && text.done <= page) return
    const spots = spotOf(text, openings, page)
    const k = spots.findIndex(Boolean)
    if (k && !text.ready) return
    stop()
    const isNamed = !!words && text.find(words, 1).length > 0
    if (k < 0 && !(isNamed && page)) return
    reader.lookFor(isNamed ? words : openings[k])
    const { hits } = reader.search
    reader.goToFind(hits.indexOf(nearest(hits, spots[k] ?? { n: page, a: 0 })))
    ui.syncFinder()
  }
  text.hurry()
  stop = text.onRead(look)
  look()
}
