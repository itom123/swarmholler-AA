import { openingsOf } from './excerpt.js'

const SEEK_MS = 160

export function seek({ reader, ui }, line) {
  const { visit, text } = reader
  if (!text) return
  const openings = openingsOf(line)
  let stop = () => {}
  if (ui.panelMode) ui.closePanel()
  const look = () => {
    if (!reader.isOpen || reader.visit !== visit) return stop()
    if (reader.phase !== 'reading') return void setTimeout(look, SEEK_MS)
    const at = openings.findIndex((words) => text.find(words, 1).length)
    if (at < 0 || at && !text.ready) return text.ready && stop()
    stop()
    reader.lookFor(openings[at])
    reader.goToFind(0)
    ui.syncFinder()
  }
  text.hurry()
  stop = text.onRead(look)
  look()
}
