import { useMemo, useRef, useState } from 'react'
import { toast } from '@/app/toast'
import { FILES } from '@/copy/files'
import { copyWithToast } from './clipboard'
import { actions, current, type Arrival, type Item, type ItemMeta, type User, type Visibility } from '@/proto/store'
import { citationOf } from './citation'
import { canAdd, indexed } from './user-library'

const PREVIEW_TYPES = new Set(['application/pdf', 'text/plain', 'image/png', 'image/jpeg', 'image/gif', 'image/webp', 'audio/mpeg', 'audio/mp4', 'audio/wav', 'video/mp4', 'video/webm', 'video/quicktime'])
const DOWNLOAD_GAP_MS = 700
const OFFER_MS = 8000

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

export async function copyCitation(item: Item) {
  const { text, html } = citationOf({ kind: item.kind, ...indexed(item).meta, title: titleOf(item) })
  try {
    const typed = (type: string, content: string) => new Blob([content], { type })
    await navigator.clipboard.write([new ClipboardItem({ 'text/plain': typed('text/plain', text), 'text/html': typed('text/html', html) })])
    toast.success(FILES.citationCopied)
  } catch { await copyWithToast(text, FILES.citationCopied) }
}

const notMine = (list: readonly Item[]) => list.filter((item) => canAdd(item, current().items, current().viewerId))


export function offerVault(list: readonly Item[]) {
  if (!notMine(list).length) return
  toast(FILES.downloading(list.length), {
    description: list.length === 1 ? titleOf(list[0]) : undefined,
    duration: OFFER_MS,
    action: { label: FILES.addToVault, onAction: () => { void addToVault(list) } },
  })
}

const orSayWhy = (work: Promise<unknown>) => { work.catch((failure: Error) => { toast.error(failure.message) }) }
export const retryArrival = ({ id }: Arrival) => orSayWhy(actions.retryArrival(id))
export const dropArrival = ({ id }: Arrival) => orSayWhy(actions.dropArrival(id))

export function downloadItems(list: readonly Item[]) {
  offerVault(list)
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

async function didWork(work: () => Promise<unknown>) {
  try {
    await work()
    return true
  } catch {
    toast.error(FILES.failed(1))
    return false
  }
}

async function apply(list: readonly Item[], work: (item: Item) => Promise<unknown>, message: (n: number) => string) {
  const { done, failed } = await runEach(list, work)
  if (done.length) toast.success(message(done.length))
  if (failed) toast.error(FILES.failed(failed))
}

export const addToVault = (list: readonly Item[]) => apply(notMine(list), (item) => actions.keepItem(item.id), FILES.added)
export const retryItem = (item: Item) => apply([item], () => actions.retryJob(item.id), () => FILES.queued)
export const restoreItems = (list: readonly Item[]) => apply(list, (item) => actions.restoreItem(item.id), FILES.restored)
export const purgeItems = (list: readonly Item[]) => apply(list, (item) => actions.purgeItem(item.id), FILES.purged)
export const setItemsVisibility = (list: readonly Item[], visibility: Visibility) =>
  apply(list.filter((item) => item.visibility !== visibility), (item) => actions.setVisibility(item.id, visibility), visibility === 'public' ? FILES.published : FILES.unpublished)

export async function trashItems(list: readonly Item[]) {
  const { done, failed } = await runEach(list, (item) => actions.deleteItem(item.id))
  if (done.length) toast(FILES.trashed(done.length), { action: { label: FILES.undo, onAction: () => { void restoreItems(done) } } })
  if (failed) toast.error(FILES.failed(failed))
}

export async function leaveItems(list: readonly Item[]) {
  const own = new Map<string, Partial<ItemMeta>>()
  const { done, failed } = await runEach(list, async ({ id }) => { own.set(id, await actions.leaveItem(id)) })
  const undo = () => apply(done, ({ id }) => actions.keepItem(id, own.get(id)), FILES.added)
  if (done.length) toast(FILES.left(done.length), { action: { label: FILES.undo, onAction: () => { void undo() } } })
  if (failed) toast.error(FILES.failed(failed))
}

export async function removeCover({ id }: Item) {
  const show = (shown: boolean) => didWork(() => actions.showCover(id, shown))
  if (await show(false)) toast(FILES.coverRemoved, { action: { label: FILES.undo, onAction: () => { void show(true) } } })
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
  const last = useRef<string | null>(null)
  const pick = (item: Item, on: boolean, range: boolean) => {
    const from = range ? list.findIndex((entry) => entry.id === last.current) : -1
    const to = list.indexOf(item)
    set(from < 0 || to < 0 ? [item] : list.slice(Math.min(from, to), Math.max(from, to) + 1), on)
    last.current = item.id
  }
  return { selected, has: (id: string) => ids.has(id), set, pick, clear: () => setIds(new Set()) }
}

export type Selection = ReturnType<typeof useSelection>
