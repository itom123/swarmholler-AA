import type { KeyboardEvent as ReactKeyboardEvent } from 'react'

const SEARCH = 'input[type="search"]'
const ROW = '[data-row]'
const shown = (element: HTMLElement) => element.getClientRects().length > 0
const visible = (root: ParentNode, selector: string) => [...root.querySelectorAll<HTMLElement>(selector)].filter(shown)
const plain = (event: { altKey: boolean; ctrlKey: boolean; metaKey: boolean; shiftKey: boolean }) => !event.altKey && !event.ctrlKey && !event.metaKey && !event.shiftKey

export function focusSearch(): boolean {
  const field = visible(document, SEARCH)[0] as HTMLInputElement | undefined
  field?.focus()
  field?.select()
  return !!field
}

export function wantsSearch(event: KeyboardEvent): boolean {
  if (document.querySelector('[role="dialog"], [role="alertdialog"]')) return false
  const target = event.target as HTMLElement | null
  if (event.key === '/') return !event.ctrlKey && !event.metaKey && !event.altKey && !target?.closest('input, textarea, select, [contenteditable="true"]')
  return event.key.toLowerCase() === 'k' && (event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey
}

export function moveByRow(event: ReactKeyboardEvent<HTMLElement>) {
  const step = event.key === 'ArrowDown' ? 1 : event.key === 'ArrowUp' ? -1 : 0
  const target = event.target as HTMLElement
  if (!step || !plain(event) || event.defaultPrevented) return
  const inSearch = target.matches(SEARCH)
  const row = target.closest('li, tr')
  if (!inSearch && (!row?.querySelector(ROW) || target.closest('[role="menu"], [aria-expanded="true"]'))) return
  const rows = visible(event.currentTarget, ROW)
  const next = inSearch ? rows.find((entry) => target.compareDocumentPosition(entry) & Node.DOCUMENT_POSITION_FOLLOWING) : rows[rows.findIndex((entry) => row!.contains(entry)) + step]
  if (next && (step === 1 || !inSearch)) next.focus()
  else if (step === -1 && !inSearch) visible(event.currentTarget, SEARCH)[0]?.focus()
  else return
  event.preventDefault()
}
