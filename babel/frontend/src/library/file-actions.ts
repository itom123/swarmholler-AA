import { useMemo, useState } from 'react'
import { toast } from '@/app/toast'
import { FILES } from '@/copy/files'
import { actions, type Item, type User, type Visibility } from '@/proto/store'

const PREVIEW_TYPES = new Set(['application/pdf', 'text/plain', 'image/png', 'image/jpeg', 'image/gif', 'image/webp', 'audio/mpeg', 'audio/mp4', 'audio/wav', 'video/mp4', 'video/webm', 'video/quicktime'])
const DOWNLOAD_GAP_MS = 700

export const titleOf = (item: Item) => item.meta.title || item.file.name
export const canPreview = (item: Item) => PREVIEW_TYPES.has(item.file.mime.split(';')[0].trim().toLowerCase())
export const downloadPath = (item: Item) => `/api/v2/items/${item.id}/download`
export const previewPath = (item: Item) => `${downloadPath(item)}?inline=1`
export const itemLink = (item: Item) => `${location.origin}/item/${item.id}`
export const canManage = (viewer: User | null, item: Item) => !!viewer && (viewer.role === 'admin' || viewer.id === item.ownerId)
export const removedByAdmin = (viewer: User | null, item: Item) => viewer?.role !== 'admin' && item.deletedBy != null && item.deletedBy !== viewer?.id

export function splitFileName(name: string): { base: string; suffix: string } {
  const dot = name.lastIndexOf('.')
  return dot > 0 ? { base: name.slice(0, dot), suffix: name.slice(dot) } : { base: name, suffix: '' }
}

export async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text)
      return true
    }
  } catch { }
  const area = document.createElement('textarea')
  area.value = text
  area.setAttribute('readonly', '')
  area.style.position = 'fixed'
  area.style.opacity = '0'
  const host = document.activeElement?.closest('[role="dialog"],[role="alertdialog"]') ?? document.body
  host.append(area)
  area.select()
  let copied = false
  try { copied = document.execCommand('copy') } catch { }
  area.remove()
  return copied
}

export async function copyWithToast(text: string, done: string) {
  if (await copyText(text)) toast.success(done)
  else toast.error(FILES.copyFailed)
}

export function downloadItems(list: readonly Item[]) {
  list.forEach((item, index) => {
    window.setTimeout(() => {
      const link = document.createElement('a')
      link.href = downloadPath(item)
      link.download = item.file.name
      document.body.append(link)
      link.click()
      link.remove()
    }, index * DOWNLOAD_GAP_MS)
  })
}

export async function runEach(list: readonly Item[], work: (item: Item) => Promise<unknown>) {
  const done: Item[] = []
  let failed = 0
  for (const item of list) {
    try {
      await work(item)
      done.push(item)
    } catch {
      failed += 1
    }
  }
  return { done, failed }
}

async function apply(list: readonly Item[], work: (item: Item) => Promise<unknown>, message: (n: number) => string) {
  const { done, failed } = await runEach(list, work)
  if (done.length) toast.success(message(done.length))
  if (failed) toast.error(FILES.failed(failed))
}

export const restoreItems = (list: readonly Item[]) => apply(list, (item) => actions.restoreItem(item.id), FILES.restored)
export const purgeItems = (list: readonly Item[]) => apply(list, (item) => actions.purgeItem(item.id), FILES.purged)
export const setItemsVisibility = (list: readonly Item[], visibility: Visibility) =>
  apply(list.filter((item) => item.visibility !== visibility), (item) => actions.setVisibility(item.id, visibility), visibility === 'public' ? FILES.published : FILES.unpublished)

export async function trashItems(list: readonly Item[]) {
  const { done, failed } = await runEach(list, (item) => actions.deleteItem(item.id))
  if (done.length) toast(FILES.trashed(done.length), { action: { label: FILES.undo, onAction: () => { void restoreItems(done) } } })
  if (failed) toast.error(FILES.failed(failed))
}

export function useSelection(list: readonly Item[]) {
  const [ids, setIds] = useState<ReadonlySet<string>>(() => new Set())
  const selected = useMemo(() => list.filter((item) => ids.has(item.id)), [list, ids])
  const set = (items: readonly Item[], on: boolean) => setIds((current) => {
    const next = new Set(current)
    for (const item of items) {
      if (on) next.add(item.id)
      else next.delete(item.id)
    }
    return next
  })
  return { selected, has: (id: string) => ids.has(id), set, clear: () => setIds(new Set()) }
}

export type Selection = ReturnType<typeof useSelection>
