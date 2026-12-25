import { A } from '@/app/router'
import { indexed } from '@/library/user-library'
import type { Item } from '@/proto/store'
import { clothOf } from './kit'

export function Shelf({ items }: { items: readonly Item[] }) {
  return (
    <ul className="shelf">
      {items.map((item) => {
        const { meta, name } = indexed(item)
        return (
          <li key={item.id}>
            <A className="cover" to={`/item/${item.id}`} data-kind={item.kind} data-cloth={clothOf(item.coverHue)}>
              <span className="cover__title">{name}</span>
              {meta.authors.length > 0 && <span className="cover__by">{meta.authors[0]}</span>}
            </A>
          </li>
        )
      })}
    </ul>
  )
}
