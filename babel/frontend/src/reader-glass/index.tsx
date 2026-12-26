import { flushSync } from 'react-dom'
import { createRoot } from 'react-dom/client'
import { glassStarted } from '@/ui/glass-start'
import { Slider, Toggle } from './controls'
import { Halo, rememberHalos } from './halo'
import { Pills, Segments } from './lens'
import { idOf, lookAround, type Look } from './look'
import { openFromButtons, shade } from './setting'
import { pictureStage, type Engine } from './stage'
import { Bar, Button, keep } from './surfaces'
import { Ticks } from './ticks'

const WATCHED = ['aria-checked', 'aria-selected', 'aria-pressed', 'aria-expanded', 'class', 'data-chrome', 'data-night', 'data-theme', 'disabled', 'hidden']

function Dress({ look }: { look: Look }) {
  const { switches, ticks, sliders, groups, choices, bars, pills, buttons, solid } = look
  return (
    <>
      {bars.map((at) => <Bar key={idOf(at)} at={at} isButton={false} />)}
      {buttons.map((at) => <Bar key={idOf(at)} at={at} isButton />)}
      {solid.map((at) => <Button key={idOf(at)} at={at} />)}
      {pills.map(({ at, lit }) => <Pills key={idOf(at)} at={at} lit={lit} />)}
      {groups.map(({ at, chosen, from, upright }) => <Segments key={idOf(at)} at={at} chosen={chosen} from={from} upright={upright} />)}
      {switches.map(({ at, on, off }) => <Toggle key={idOf(at)} at={at} on={on} off={off} />)}
      {sliders.map((at) => <Slider key={idOf(at)} at={at} />)}
      {choices.map(({ at, around, group, isAlone }) => <Halo key={idOf(at)} at={at} around={around} group={group} isAlone={isAlone} />)}
      <Ticks all={ticks} />
    </>
  )
}

export function dress(app: Engine): () => void {
  const room = document.createElement('div')
  room.id = 'library'
  room.ariaHidden = 'true'
  const stand = document.createElement('div')
  stand.hidden = true
  room.append(stand)
  app.canvas.after(room)
  const root = createRoot(stand)
  let look = lookAround()
  let stage: ReturnType<typeof pictureStage> | null = null

  const put = () => {
    keep()
    shade()
    openFromButtons()
    look = lookAround()
    flushSync(() => root.render(<Dress look={look} />))
    changes.takeRecords()
    stage?.refresh()
  }
  const changes = new MutationObserver(put)
  const start = () => {
    put()
    stage = pictureStage(app, room, () => [...look.bars, ...look.buttons])
    changes.observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: WATCHED })
    document.addEventListener('change', put)
    document.addEventListener('click', rememberHalos, true)
  }
  let isHere = true
  void glassStarted.then(() => { if (isHere) start() })
  return () => {
    isHere = false
    changes.disconnect()
    document.removeEventListener('change', put)
    document.removeEventListener('click', rememberHalos, true)
    stage?.end()
    root.unmount()
    room.remove()
  }
}
