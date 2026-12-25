import { useState } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { A } from '@/app/router'
import { FILES } from '@/copy/files'
import { READER } from '@/copy/reader'
import { clothOf } from '@/library/cloth'
import { useCanRead } from '@/library/reader'
import { indexed } from '@/library/user-library'
import type { Item } from '@/proto/store'
import { ReadLink } from './ReadLink'
import { INK } from './tones'

export function Shelf({ items }: { items: readonly Item[] }) {
  const canRead = useCanRead()
  const [over, setOver] = useState<string | null>(null)
  return (
    <ul className="shelf" onPointerLeave={() => setOver(null)}>
      {items.map((item) => {
        const { meta, name } = indexed(item)
        return (
          <li key={item.id} onPointerEnter={(event) => { if (event.pointerType === 'mouse') setOver(item.id) }} onFocus={() => setOver(item.id)}>
            <A className="cover" to={`/item/${item.id}`} data-kind={item.kind} data-cover={item.id} data-cloth={clothOf(item.coverHue)}>
              <span className="cover__title">{name}</span>
              {meta.authors.length > 0 && <span className="cover__by">{meta.authors[0]}</span>}
            </A>
            {over === item.id && canRead(item) && (
              <GlassButton asChild size="sm" material="tinted" className={`cover-read ${INK}`}><ReadLink item={item} aria-label={READER.read(name)}>{FILES.read}</ReadLink></GlassButton>
            )}
          </li>
        )
      })}
    </ul>
  )
}
