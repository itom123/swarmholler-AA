import { A } from '@/app/router'
import { KIND_LABEL, type Item } from '@/proto/store'
import { Monogram } from './kit'

export function ItemCell({ item }: { item: Item }) {
  return (
    <span className="item-cell">
      <Monogram title={item.meta.title} hue={item.coverHue} size={36} of={item.id} />
      <span className="item-cell__text">
        {item.deletedAt === null ? <A className="item-cell__title item-cell__title--two" data-row="" to={`/item/${item.id}`}>{item.meta.title}</A> : <span className="item-cell__title item-cell__title--two">{item.meta.title}</span>}
        <span className="item-cell__kind">{KIND_LABEL[item.kind] ?? item.kind} · {item.file.ext.toUpperCase()}</span>
      </span>
    </span>
  )
}
