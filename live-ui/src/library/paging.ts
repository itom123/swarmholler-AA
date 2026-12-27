import { useCallback, useState } from 'react'
import { SECTION_PAGE_SIZE } from './page-size'

export { SECTION_PAGE_SIZE }

export type Page<T> = { items: T[]; page: number; pages: number; from: number; total: number }

export function paginate<T>(list: readonly T[], page: number, size = SECTION_PAGE_SIZE): Page<T> {
  const pages = Math.max(1, Math.ceil(list.length / size))
  const current = Math.min(pages, Math.max(1, Math.floor(page) || 1))
  const from = (current - 1) * size
  return { items: list.slice(from, from + size), page: current, pages, from, total: list.length }
}

export function usePaged<T>(list: readonly T[], resetKey = '', size = SECTION_PAGE_SIZE) {
  const [state, setState] = useState({ key: resetKey, page: 1 })
  const view = paginate(list, state.key === resetKey ? state.page : 1, size)
  const step = useCallback((dir: number) => setState({ key: resetKey, page: view.page + dir }), [resetKey, view.page])
  return { ...view, step }
}
