import { useState } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { A } from '@/app/router'
import { FILES } from '@/copy/files'
import { READER } from '@/copy/reader'
import { useCanRead } from '@/library/reader'
import { indexed } from '@/library/user-library'
import type { Item } from '@/proto/store'
import { Cover } from './Cover'
import { ReadLink } from './ReadLink'
import { INK } from './tones'

const SIZES = '(max-width: 767px) 132px, (max-width: 1023px) 17vw, 160px'

export function Shelf({ items, whole = false }: { items: readonly Item[]; whole?: boolean }) {
  const canRead = useCanRead()
  const [over, setOver] = useState<string | null>(null)
  return (
    <ul className="shelf" data-whole={whole || undefined} onPointerLeave={() => setOver(null)}>
      {items.map((item) => {
        const { meta, name } = indexed(item)
        const to = `/item/${item.id}`
        return (
          <li key={item.id} onPointerEnter={(event) => { if (event.pointerType === 'mouse') setOver(item.id) }} onFocus={() => setOver(item.id)}>
            <div className="shelf__stand">
              <Cover as={A} to={to} book={item} sizes={SIZES} tabIndex={-1} aria-hidden />
              {over === item.id && canRead(item) && (
                <GlassButton asChild size="sm" material="tinted" className={`cover-read ${INK}`}><ReadLink item={item} aria-label={READER.read(name)}>{FILES.read}</ReadLink></GlassButton>
              )}
            </div>
            <A className="caption" to={to}>
              <span className="caption__title">{name}</span>
              {meta.authors.length > 0 && <span className="caption__by">{meta.authors.join(', ')}</span>}
            </A>
          </li>
        )
      })}
    </ul>
  )
}
