import type { CSSProperties, ReactNode } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { GlassPopover, GlassPopoverContent, GlassPopoverTrigger } from '@/components/liquid-glass/glass-popover'
import { RangeSlider } from '@/components/liquid-glass/controls/RangeSlider'
import { LIGHT } from '@/copy/light'
import { clockOf, glowOf, minutesOf, skyAt } from '@/library/light-colours'
import { lights, useReader, useReaderVersion, type LightId, type LightState, type Span } from '@/library/reader'
import { BrightIcon, ClockIcon, DimIcon, LampIcon, LeftIcon, LivelyIcon, MoonIcon, RightIcon, StillIcon } from '@/views/reading/icons'
import { GlassStrip } from './GlassStrip'
import './light-panel.css'

const LAMPS: readonly LightId[] = ['candle', 'oil', 'desk', 'fire', 'sun', 'rain']
const MINUTES = ['10', '15', '25', '45'] as const
const FINE = { brightness: 0.05, warmth: 25, time: 0.25, liveliness: 0.05, day: 0.02 }

function Row({ name, label, span: [min, max, value], color, from, to, still = false }: { name: keyof typeof FINE; label: string; span: Span; color?: string; from?: ReactNode; to?: ReactNode; still?: boolean }) {
  return (
    <div className="light-row" data-still={still || undefined}>
      {from && <span className="light-row__end" aria-hidden>{from}</span>}
      <RangeSlider label={label} showValue={false} size="sm" min={min} max={max} step={FINE[name]} value={value} color={color} onChange={(next) => lights()?.set(name, next)} />
      {to && <span className="light-row__end" aria-hidden>{to}</span>}
    </div>
  )
}

function Settings({ state }: { state: LightState }) {
  const { lamp, rows, clock, left, minutes, day } = state
  if (!lamp) return <Row key="day" name="day" label={LIGHT.day} span={day} from={<DimIcon />} to={<BrightIcon />} />
  const { brightness, warmth, time, liveliness } = rows
  return (
    <>
      {brightness && <Row key={`${lamp} brightness`} name="brightness" label={LIGHT.brightness[lamp]} span={brightness} from={<DimIcon />} to={<BrightIcon />} />}
      {warmth && <Row key={`${lamp} warmth`} name="warmth" label={LIGHT.warmth} span={warmth} color={glowOf(warmth[2])} from={<span />} to={<span />} />}
      {time && (
        <div className="light-time">
          <button type="button" className="light-toggle" aria-pressed={clock} aria-label={LIGHT.clock} title={LIGHT.clock} onClick={() => lights()?.set('clock', !clock)}><ClockIcon /></button>
          <Row name="time" label={LIGHT.time} span={time} color={skyAt(time[2])} still={clock} />
          <span className="light-time__now">{clockOf(time[2])}</span>
        </div>
      )}
      {liveliness && <Row key={`${lamp} liveliness`} name="liveliness" label={LIGHT.liveliness[lamp]} span={liveliness} from={<StillIcon />} to={<LivelyIcon />} />}
      {lamp === 'candle' && left !== null && (
        <div className="light-line">
          <GlassStrip aria-label={LIGHT.minutes} size="sm" value={String(minutes)} onValueChange={(next) => lights()?.burn(Number(next))} options={MINUTES.map((value) => ({ value, label: value }))} />
          <span className="light-line__left">{minutesOf(left)}</span>
          <GlassButton size="sm" aria-label={LIGHT.moreLong} title={LIGHT.moreLong} onClick={() => lights()?.more(5)}>{LIGHT.more}</GlassButton>
        </div>
      )}
    </>
  )
}

function Side({ side }: { side: number }) {
  return (
      <GlassStrip className="light-side" aria-label={LIGHT.side} size="md" value={side < 0 ? 'left' : 'right'} onValueChange={(next) => lights()?.set('side', next === 'left' ? -1 : 1)} options={[{ value: 'left', label: <><LeftIcon /><span className="visually-hidden">{LIGHT.left}</span></> }, { value: 'right', label: <><RightIcon /><span className="visually-hidden">{LIGHT.right}</span></> }]} />
  )
}

export function LightPanel() {
  const { lights: state } = useReader()
  const version = useReaderVersion()
  const pictures = { '--pictures': `url(/reader/${version}/assets/ui/lights.webp)` } as CSSProperties
  if (!version) return <span />
  const name = LIGHT.now(state?.on.map((id) => LIGHT.lamp[id]) ?? [], state?.left ?? null)
  return (
    <GlassPopover from="top" tempo="quick">
      <GlassPopoverTrigger className="more light-menu" aria-label={name} title={LIGHT.title} data-on={!!state?.on.length || undefined} data-burning={state?.left != null || undefined}><LampIcon />{state?.left != null && <span className="light-menu__left">{Math.ceil(state.left / 60)}′</span>}</GlassPopoverTrigger>
      <GlassPopoverContent over="edge" align="end" className="light-panel" aria-label={LIGHT.title}>
        <div className="light-lamps" role="group" aria-label={LIGHT.lamps} style={pictures}>
          {LAMPS.map((id, k) => (
            <button key={id} type="button" className="light-lamp" aria-pressed={!!state?.on.includes(id)} data-chosen={state?.lamp === id || undefined} aria-label={LIGHT.lamp[id]} title={LIGHT.lamp[id]} disabled={!state} style={{ '--k': k } as CSSProperties} onClick={() => lights()?.tap(id)} />
          ))}
        </div>
        {state && <Settings state={state} />}
        {state && (
          <div className="light-line">
            {state.lamp && <Side side={state.side} />}
            <div className="light-walls" role="radiogroup" aria-label={LIGHT.wall}>
              {(['light', 'dark'] as const).map((wall) => <button key={wall} type="button" role="radio" className="light-wall" data-wall={wall} aria-checked={state.wall === wall} aria-label={LIGHT.walls[wall]} title={LIGHT.walls[wall]} onClick={() => lights()?.wall(wall)} />)}
            </div>
            <button type="button" className="light-toggle" aria-pressed={state.dark} aria-label={LIGHT.dark} title={LIGHT.dark} onClick={() => lights()?.dark(!state.dark)}><MoonIcon /></button>
          </div>
        )}
      </GlassPopoverContent>
    </GlassPopover>
  )
}
