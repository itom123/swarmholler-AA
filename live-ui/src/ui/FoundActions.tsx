import { useEffect, useId, useRef, type FocusEvent, type ReactElement } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { T, fill } from '@/library/copy'
import type { Deed, Place } from '@/library/found'
import { saveFile } from '@/library/useHandoff'
import { BookIcon, CloseIcon, DownloadIcon, PlusIcon } from './icons'
import { MoreMenu, type MenuEntry } from './MoreMenu'
import { Meter } from './parts'
import { SOFT } from './tones'
import { useMedia } from './use-wide'

const SHORT = 28
const ICON: Record<Deed, ReactElement> = { read: <BookIcon />, add: <PlusIcon />, download: <DownloadIcon /> }

export const useRoom = () => useMedia('(min-width: 1200px)')
export const comingLabel = (title: string, word: string = T.statusLabel.downloading) => `${title}, ${word}`

type Props = {
  title: string
  tone: string
  place: Place
  deeds: readonly Deed[]
  room: boolean
  row?: boolean
  off?: boolean
  busy?: boolean
  trouble?: string
  words?: Partial<Record<Deed | 'coming', string>>
  entries?: readonly MenuEntry[]
  entryBusy?: boolean
  onDeed: (deed: Deed) => unknown
  onAgain: () => unknown
  onWarm: () => void
}

export function useKeptFocus<E extends HTMLElement = HTMLDivElement>(state: string) {
  const box = useRef<E>(null)
  const held = useRef(false)
  useEffect(() => {
    if (held.current && document.activeElement === document.body) box.current?.querySelector<HTMLElement>('[data-main]')?.focus({ preventScroll: true })
  }, [state])
  return {
    ref: box,
    onFocus: () => { held.current = true },
    onBlur: ({ currentTarget, relatedTarget }: FocusEvent) => { if (!currentTarget.contains(relatedTarget)) held.current = false },
  }
}

export function FoundActions({ title, tone, place, deeds, room, row, off, busy, trouble, words, entries = [], entryBusy, onDeed, onAgain, onWarm }: Props) {
  const settled = place.at === 'here' || place.at === 'coming'
  const why = settled ? '' : trouble ?? (place.at === 'failed' ? place.why : '')
  const box = useKeptFocus(why ? 'failed' : place.at)
  const reason = useId()
  const main = { 'data-main': '', ...(row && { 'data-row': '' }) }

  const more = (inside: readonly MenuEntry[], insideBusy = false) => inside.length + entries.length > 0 && (
    <MoreMenu label={fill(T.moreA11y, { title })} entries={[...inside, '-', ...entries]} busy={entryBusy || insideBusy} />
  )
  const entry = (deed: Deed): MenuEntry => ({ label: words?.[deed] ?? T.vault[deed], onSelect: () => void onDeed(deed), disabled: off || (busy && deed === 'download') })
  const behind = (list: readonly Deed[]) => more(list.map(entry), busy && list.includes('download'))

  if (place.at === 'coming') {
    return (
      <div className="found" {...box}>
        <Meter label={comingLabel(title, words?.coming)} share={place.share} tabIndex={-1} {...main} />
        <GlassButton key="stop" size="md" className="more" aria-label={fill(T.vault.cancelA11y, { title })} title={T.cancel} disabled={!place.stop} onClick={place.stop}><CloseIcon /></GlassButton>
        {more([])}
      </div>
    )
  }

  if (place.at === 'here') {
    const save: MenuEntry = { label: T.vault.download, onSelect: () => saveFile(place.file) }
    const both = room || !place.link || !entries.length
    return (
      <div className="found" {...box}>
        {place.link && <GlassButton asChild size="md" material="tinted" className={tone} icon={<BookIcon />} iconPosition="start" {...main}>{place.link}</GlassButton>}
        {both && (
          <GlassButton asChild size="md" material="tinted" className={place.link ? SOFT : tone} icon={<DownloadIcon />} iconPosition="start" {...(!place.link && main)}>
            <a href={place.file}>{T.vault.download}</a>
          </GlassButton>
        )}
        {more(both ? [] : [save])}
      </div>
    )
  }

  if (why) {
    return (
      <div className="found" {...box}>
        <p id={reason} className="found__why" role="status" title={why} data-long={why.length > SHORT || undefined}>{why}</p>
        <GlassButton key="again" size="md" material="tinted" className={SOFT} disabled={off} aria-describedby={reason} onClick={onAgain} {...main}>{T.vault.again}</GlassButton>
        {behind(deeds.filter((deed) => (deed === 'download') === !trouble))}
      </div>
    )
  }

  const shown = room ? deeds : deeds.slice(0, 1)
  return (
    <div className="found" {...box}>
      {shown.map((deed, i) => (
        <GlassButton
          key={deed}
          size="md"
          material="tinted"
          className={i ? SOFT : tone}
          icon={busy && deed === 'download' ? <span className="spin" /> : ICON[deed]}
          iconPosition="start"
          disabled={off}
          onClick={() => onDeed(deed)}
          {...(deed === 'read' && { onPointerEnter: onWarm, onFocus: onWarm })}
          {...(!i && main)}
        >
          {words?.[deed] ?? T.vault[deed]}
        </GlassButton>
      ))}
      {behind(deeds.slice(shown.length))}
    </div>
  )
}
