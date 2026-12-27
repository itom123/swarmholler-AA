import { useCallback, useState, type ComponentPropsWithoutRef, type CSSProperties, type ElementType, type Ref } from 'react'
import { clothOf } from '@/library/cloth'
import { picturesOf, USUAL_SHAPE } from '@/library/covers'
import { isArrival, labelOf, type Book } from '@/library/user-library'
import './cover.css'

const JACKETS = 4
const LENGTHS = [22, 46, 90]

const lost = new Set<string>()

type Own<T extends ElementType> = { as?: T; book: Book; sizes: string; eager?: boolean; small?: boolean; shape?: number | null; className?: string; style?: CSSProperties; ref?: Ref<HTMLElement> }
type Props<T extends ElementType> = Own<T> & Omit<ComponentPropsWithoutRef<T>, keyof Own<T>>

function Picture({ item, sizes, eager, onLost }: { item: Extract<Book, { file: unknown }>; sizes: string; eager: boolean; onLost: () => void }) {
  const [isShown, setShown] = useState(false)
  const { width, height } = item.file.cover!
  const ref = useCallback((picture: HTMLImageElement | null) => { if (picture?.complete && picture.naturalWidth) setShown(true) }, [])
  return (
    <img
      {...picturesOf(item)} ref={ref} className="cover__art" data-shown={isShown || undefined} sizes={sizes} width={width} height={height} alt="" decoding="async"
      loading={eager ? 'eager' : 'lazy'} draggable={false} onLoad={() => setShown(true)} onError={onLost}
    />
  )
}

const initialsOf = (title: string) => title.replace(/[^\p{L}\p{N} ]/gu, '').trim().split(/\s+/).slice(0, 2).map((word) => [...word][0] ?? '').join('').toUpperCase() || '·'

export function Cover<T extends ElementType = 'span'>({ as, book, sizes, eager = false, small = false, shape, className = '', style, ref, ...rest }: Props<T>) {
  const Host: ElementType = as ?? 'span'
  const item = isArrival(book) ? null : book
  const art = item?.file.cover ?? null
  const [failed, setFailed] = useState<string | null>(null)
  const hasArt = art !== null && failed !== art.version && !lost.has(art.version)
  const { title, authors } = labelOf(book)
  const look = { '--shape': hasArt ? art.width / art.height : shape ?? USUAL_SHAPE, ...(hasArt && { '--tint': `#${art.tint}` }), ...style } as CSSProperties
  return (
    <Host
      ref={ref} className={`cover ${className}`} style={look} data-cover={book.id} data-cloth={clothOf(book.coverHue)} data-kind={book.kind} data-small={small || undefined}
      {...(hasArt ? { 'data-art': '' } : { 'data-jacket': Math.floor(book.coverHue) % JACKETS, 'data-length': LENGTHS.filter((most) => title.length > most).length })}
      {...rest}
    >
      {hasArt
        ? <Picture key={art.version} item={item!} sizes={sizes} eager={eager} onLost={() => { lost.add(art.version); setFailed(art.version) }} />
        : small ? initialsOf(title) : <span className="cover__jacket"><span className="cover__title">{title}</span>{authors.length > 0 && <span className="cover__by">{authors.join(', ')}</span>}</span>}
    </Host>
  )
}

export function Thumb({ book, size = 40, ...rest }: { book: Book; size?: number } & Partial<Omit<Props<'span'>, 'book' | 'size' | 'as'>>) {
  return <span className="thumb" style={{ '--slot': `${size}px` } as CSSProperties} aria-hidden><Cover book={book} sizes={`${size}px`} small {...rest} /></span>
}
