const PAGES = '.pages'

export const isPages = (id) => id.endsWith(PAGES)
export const itemOf = (id) => (isPages(id) ? id.slice(0, -PAGES.length) : id)
export const pagesOf = (id) => itemOf(id) + PAGES
export const otherOf = (id) => (isPages(id) ? itemOf(id) : pagesOf(id))
