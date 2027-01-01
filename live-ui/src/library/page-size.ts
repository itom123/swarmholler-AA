export const SECTION_PAGE_SIZE = 25

export type Page<T> = { items: T[]; page: number; pages: number; from: number; total: number }

export function paginate<T>(list: readonly T[], page: number, size = SECTION_PAGE_SIZE, first = size): Page<T> {
  const pages = 1 + Math.max(0, Math.ceil((list.length - first) / size))
  const current = Math.min(pages, Math.max(1, Math.floor(page) || 1))
  const end = first + (current - 1) * size
  const from = current === 1 ? 0 : end - size
  return { items: list.slice(from, end), page: current, pages, from, total: list.length }
}
