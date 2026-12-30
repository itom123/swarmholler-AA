import { useEffect, useRef, type CSSProperties } from 'react'
import { NOTEBOOK } from '@/copy/notebook'
import { A } from '@/app/router'
import { draw, drawingOf } from '@/library/ink'
import { notebookPath, smallOf, type Notebook } from '@/library/notebooks'
import { paintSoon } from '@/library/paint-soon'
import { leaveFrom } from '@/views/notebook/motion'
import './notebooks.css'

const WIDTH = 150
const [THIN, THICK, EACH] = [3, 30, 0.42]

function First({ page }: { page: Notebook['first'] }) {
  const canvas = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    let over = false
    let stop = () => {}
    smallOf(page.revision).then((said) => {
      if (over || !said) return
      stop = paintSoon(() => {
        const { current: sheet } = canvas
        if (!sheet) return
        const sharp = Math.min(2, window.devicePixelRatio || 1)
        sheet.width = WIDTH * sharp
        sheet.height = (WIDTH * sharp * 4) / 3
        draw(sheet, page, drawingOf(said), page.top, page.top + (page.wide * 4) / 3)
        sheet.dataset.drawn = ''
      })
    }, () => {})
    return () => { over = true; stop() }
  }, [page])
  return <canvas ref={canvas} aria-hidden />
}

export function NotebookShelf({ notebooks }: { notebooks: readonly Notebook[] }) {
  return (
    <ul className="notebooks" aria-label={NOTEBOOK.shelf}>
      {notebooks.map((one) => (
        <li key={one.id}>
          <A
            to={notebookPath(one.id)}
            className="nb"
            data-row=""
            aria-label={NOTEBOOK.open(one.title, one.pages)}
            onClick={({ currentTarget }) => leaveFrom(one.id, currentTarget.querySelector('.nb__body')!.getBoundingClientRect())}
          >
            <span className="nb__stand">
              <span className="nb__body" style={{ '--thick': `${Math.min(THICK, THIN + one.pages * EACH).toFixed(1)}px` } as CSSProperties}>
                <span className="nb__back" />
                <span className="nb__side" />
                <span className="nb__foot" />
                <span className="nb__face"><First page={one.first} /></span>
              </span>
            </span>
            <span className="caption__title">{one.title}</span>
          </A>
        </li>
      ))}
    </ul>
  )
}
