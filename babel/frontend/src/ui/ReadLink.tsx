import type { AnchorHTMLAttributes } from 'react'
import { A } from '@/app/router'
import { noteCover, readPath, startReader } from '@/library/reader'
import type { Item } from '@/proto/store'

export function ReadLink({ item, ...rest }: { item: Item } & AnchorHTMLAttributes<HTMLAnchorElement>) {
  return <A to={readPath(item)} onPointerEnter={startReader} onFocus={startReader} onClick={() => noteCover(item.id)} {...rest} />
}
