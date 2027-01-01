import { useCallback, useState } from 'react'
import { paginate, SECTION_PAGE_SIZE } from './page-size'

export { SECTION_PAGE_SIZE }

export function usePaged<T>(list: readonly T[], resetKey = '', size = SECTION_PAGE_SIZE, first = size) {
  const [state, setState] = useState({ key: resetKey, page: 1 })
  const view = paginate(list, state.key === resetKey ? state.page : 1, size, first)
  const step = useCallback((dir: number) => setState({ key: resetKey, page: view.page + dir }), [resetKey, view.page])
  return { ...view, step }
}
