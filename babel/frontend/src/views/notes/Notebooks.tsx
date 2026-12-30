import { useEffect, useRef } from 'react'
import { NOTEBOOK } from '@/copy/notebook'
import { A } from '@/app/router'
import { draw, drawingOf } from '@/library/ink'
import { notebookPath, smallOf, type Notebook } from '@/library/notebooks'
import { paintSoon } from '@/library/paint-soon'
import { leaveFrom } from '@/views/notebook/motion'
import './notebooks.css'

const SHARPEST = 3
const STACKS = [2, 6, 24]
const stackOf = (pages: number) => STACKS.filter((least) => pages >= least).length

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
        const sharp = Math.min(SHARPEST, window.devicePixelRatio || 1)
        sheet.width = Math.round(sheet.clientWidth * sharp)
        sheet.height = Math.round(sheet.clientHeight * sharp)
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
            <span className="nb__body" data-stack={stackOf(one.pages)}><First page={one.first} /></span>
            <span className="caption__title">{one.title}</span>
          </A>
        </li>
      ))}
    </ul>
  )
}
