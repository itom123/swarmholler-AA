export const NOTEBOOK = {
  shelf: 'Notebooks',
  open: (title: string, pages: number) => `${title}, ${pages === 1 ? '1 page' : `${pages} pages`}`,
  back: 'Back',
  all: 'All pages',
  pages: 'Pages',
  page: (n: number) => `Page ${n}`,
  before: 'Previous page',
  next: 'Next page',
  place: 'Place on the page',
  gone: 'This notebook is not here',
  lost: 'The page did not arrive',
  again: 'Try again',
}
