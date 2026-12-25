import type { AnchorHTMLAttributes } from 'react'
import { A } from '@/app/router'
import { noteCover, readPath, startReader } from '@/library/reader'
import type { Book } from '@/library/user-library'

export function ReadLink({ item, ...rest }: { item: Book } & AnchorHTMLAttributes<HTMLAnchorElement>) {
  return <A to={readPath(item)} onPointerEnter={startReader} onFocus={startReader} onClick={() => noteCover(item.id)} {...rest} />
}
