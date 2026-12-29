import { useCallback, useLayoutEffect, useRef, useState, type ComponentPropsWithoutRef, type CSSProperties, type ElementType, type Ref } from 'react'
import { jacketWithDesign, jacketOf } from '@/library/cloth'
import { paint } from '@/library/jacket'
import { picturesOf, USUAL_SHAPE } from '@/library/covers'
import { isArrival, labelOf, type Book } from '@/library/user-library'
import './cover.css'

const lost = new Set<string>()

type Own<T extends ElementType> = { as?: T; book: Book; sizes: string; eager?: boolean; small?: boolean; shape?: number | null; cloth?: string | null; className?: string; style?: CSSProperties; ref?: Ref<HTMLElement> }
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

function Binding({ book, cloth, small, aspect }: { book: Book; cloth?: string | null; small: boolean; aspect: number }) {
  const ref = useRef<HTMLCanvasElement>(null)
  const { title, authors } = labelOf(book)
  useLayoutEffect(() => {
    const canvas = ref.current!
    const jacket = cloth ? { ...jacketWithDesign(book), cloth } : jacketWithDesign(book)
    const draw = (width: number) => paint(canvas, jacket, aspect, Math.min(1024, Math.ceil(width * Math.max(2, devicePixelRatio))), small)
    const observer = new ResizeObserver(([entry]) => {
      if (entry.contentRect.width) draw(entry.contentRect.width)
    })
    observer.observe(canvas)
    return () => observer.disconnect()
  }, [book, cloth, small, aspect])
  return (
    <>
      <canvas ref={ref} className="cover__jacket" aria-hidden />
      <span className="visually-hidden">
        <span className="cover__title" dir="auto">{title}</span>
        {authors.length > 0 && <><br /><span className="cover__by" dir="auto">{authors.join(', ')}</span></>}
      </span>
    </>
  )
}

export function Cover<T extends ElementType = 'span'>({ as, book, sizes, eager = false, small = false, shape, cloth, className = '', style, ref, ...rest }: Props<T>) {
  const Host: ElementType = as ?? 'span'
  const item = isArrival(book) ? null : book
  const art = item?.file.cover ?? null
  const [failed, setFailed] = useState<string | null>(null)
  const hasArt = art !== null && failed !== art.version && !lost.has(art.version)
  const aspect = hasArt ? art.width / art.height : shape ?? USUAL_SHAPE
  const look: CSSProperties & Record<`--${string}`, string | number> = { '--shape': aspect, ...(hasArt ? { '--tint': `#${art.tint}` } : { '--cloth': cloth ?? jacketWithDesign(book).cloth }), ...style }
  return (
    <Host
      ref={ref} className={`cover ${className}`} style={look} data-cover={book.id} data-kind={book.kind} data-small={small || undefined}
      {...(hasArt ? { 'data-art': '' } : { 'data-jacket': '' })}
      {...rest}
    >
      {hasArt
        ? <Picture key={art.version} item={item!} sizes={sizes} eager={eager} onLost={() => { lost.add(art.version); setFailed(art.version) }} />
        : <Binding book={book} cloth={cloth} small={small} aspect={aspect} />}
    </Host>
  )
}

export function Thumb({ book, size = 40, ...rest }: { book: Book; size?: number } & Partial<Omit<Props<'span'>, 'book' | 'size' | 'as'>>) {
  return <span className="thumb" style={{ '--slot': `${size}px` } as CSSProperties} aria-hidden><Cover book={book} sizes={`${size}px`} small {...rest} /></span>
}
