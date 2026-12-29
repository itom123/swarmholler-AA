import { useEffect, useRef, useState, type KeyboardEvent, type MouseEvent, type ReactNode } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import Checkbox from '@/components/liquid-glass/controls/Checkbox'
import { GlassDialog, GlassDialogClose, GlassDialogContent, GlassDialogFooter, GlassDialogTitle } from '@/components/liquid-glass/glass-dialog'
import { navigate } from '@/app/router'
import { toast } from '@/app/toast'
import { FILES } from '@/copy/files'
import { copyWithToast } from '@/library/clipboard'
import {
  addToVault, canManage, canPreview, copyCitation, downloadItems, itemLink, leaveItems, previewPath, purgeItems, rejectCover, removedByAdmin, restoreItems,
  setItemsVisibility, splitFileName, titleOf, trashItems, type Selection,
} from '@/library/file-actions'
import { addToReading, openBook, useCanRead } from '@/library/reader'
import { SHELF } from '@/copy/shelf'
import { useShelf } from '@/library/shelf'
import { canAdd, isKept, readingName } from '@/library/user-library'
import { actions, formatSize, KIND_LABEL, useStore, userById, viewerOf, type Item } from '@/proto/store'
import { ConfirmDialog } from './ConfirmDialog'
import { GlassField } from './GlassField'
import { CloseIcon, DownloadIcon } from './icons'
import { Facts, Stamp } from './kit'
import { MoreMenu, type MenuEntry } from './MoreMenu'
import { useWide } from './use-wide'

export type Moderation = 'unpublish' | 'restore_public' | 'remove'
type Open = 'rename' | 'info' | 'purge' | null

const CONTROLS = 'a,button,input,textarea,select,label'

function RenameDialog({ item, onClose }: { item: Item; onClose: () => void }) {
  const [{ base, suffix }] = useState(() => splitFileName(item.file.name))
  const [value, setValue] = useState(base)
  const [error, setError] = useState('')
  const save = async () => {
    try {
      await actions.renameItem(item.id, value.trim() + suffix)
      toast.success(FILES.renamed)
    } catch (failure) {
      setError((failure as Error).message)
      throw failure
    }
  }
  return (
    <ConfirmDialog form title={FILES.renameTitle} confirm={FILES.rename} disabled={!value.trim()} onConfirm={save} onClose={onClose}>
      <GlassField
        size="lg"
        name="file-name"
        aria-label={FILES.fileName}
        autoFocus
        autoComplete="off"
        spellCheck={false}
        value={value}
        onValueChange={(next: string) => { setValue(next); setError('') }}
        onKeyDown={(event) => { if (event.key === 'Enter' && value.trim()) void save().then(onClose, () => {}) }}
        end={suffix || undefined}
        clearable={false}
        className="w-full"
        aria-invalid={!!error || undefined}
      />
      {error && <p className="fld__error" role="alert">{error}</p>}
    </ConfirmDialog>
  )
}

function InfoDialog({ item, onClose }: { item: Item; onClose: () => void }) {
  const owner = useStore((s) => userById(s, item.ownerId))
  const viewer = useStore(viewerOf)
  const labels = FILES.labels
  const rows: [string, ReactNode][] = [
    [labels.name, item.file.name],
    [labels.title, titleOf(item)],
    [labels.type, KIND_LABEL[item.kind] ?? item.kind],
    [labels.format, item.file.ext.toUpperCase()],
    [labels.size, formatSize(item.file.size)],
    ...(item.file.pages == null ? [] : [[labels.pages, item.file.pages] as [string, ReactNode]]),
    [labels.owner, owner && (owner.showOnPublic || canManage(viewer, item)) ? owner.displayName : 'A member'],
    [labels.visibility, item.visibility === 'public' ? 'Public' : 'Private'],
    [labels.added, <Stamp at={item.createdAt} />],
    [labels.changed, <Stamp at={item.updatedAt} />],
    [labels.checksum, <code>{item.file.sha256}</code>],
  ]
  if (item.deletedAt !== null) rows.push([labels.deleted, <Stamp at={item.deletedAt} />])
  else rows.push([labels.link, <code>{itemLink(item)}</code>])
  return (
    <GlassDialog open onOpenChange={(open) => !open && onClose()}>
      <GlassDialogContent>
        <GlassDialogTitle>{FILES.infoTitle}</GlassDialogTitle>
        <div className="file-info"><Facts rows={rows} /></div>
        <GlassDialogFooter><GlassDialogClose>{FILES.close}</GlassDialogClose></GlassDialogFooter>
      </GlassDialogContent>
    </GlassDialog>
  )
}

type Options = { onModerate?: (action: Moderation) => Promise<void>; onTrashed?: () => void; editing?: boolean }

export function useFileActions(item: Item, { onModerate, onTrashed, editing = false }: Options = {}) {
  const viewer = useStore(viewerOf)
  const [open, setOpen] = useState(false)
  const [dialog, setDialog] = useState<Open>(null)
  const canRead = useCanRead()
  const { stock } = useShelf(viewer?.id ?? null)
  const canShelve = item.kind === 'book' && canRead(item) && !stock?.books.some((book) => book.id === readingName(item))
  const free = useStore((s) => canAdd(item, s.items, s.viewerId))
  const trashed = item.deletedAt !== null
  const manage = canManage(viewer, item)
  const kept = isKept(item) && !onModerate
  const locked = trashed && removedByAdmin(viewer, item)
  const trash = () => void (onModerate ? onModerate('remove') : trashItems([item])).then(onTrashed)
  const leave = () => void leaveItems([item])
  const close = () => setDialog(null)

  const toggleVisibility = () => {
    if (onModerate) void onModerate(item.visibility === 'public' ? 'unpublish' : 'restore_public')
    else void setItemsVisibility([item], item.visibility === 'public' ? 'private' : 'public')
  }
  const visibilityLabel = item.visibility === 'public' ? FILES.makePrivate : FILES.makePublic

  const rowProps = {
    onContextMenu: (event: MouseEvent<HTMLElement>) => {
      const target = event.target as HTMLElement
      if (!event.currentTarget.contains(target) || target.closest(CONTROLS) || window.getSelection()?.toString()) return
      event.preventDefault()
      setOpen(true)
    },
    onKeyDown: (event: KeyboardEvent<HTMLElement>) => {
      const target = event.target as HTMLElement
      if (!(manage || kept) || trashed || !event.currentTarget.contains(target) || target.closest('input[type="text"],textarea')) return
      if (event.key === 'F2' && manage) { event.preventDefault(); setDialog('rename') }
      else if (event.key === 'Delete') { event.preventDefault(); (kept ? leave : trash)() }
    },
  }

  const info: MenuEntry = { label: FILES.info, onSelect: () => setDialog('info') }
  const checksum: MenuEntry = { label: FILES.checksum, onSelect: () => void copyWithToast(item.file.sha256, FILES.checksumCopied) }
  const entries: (MenuEntry | false)[] = trashed
    ? [
        info,
        checksum,
        '-',
        manage && { label: FILES.restore, onSelect: () => void restoreItems([item]), disabled: locked },
        manage && { label: FILES.purge, onSelect: () => setDialog('purge'), destructive: true, disabled: locked },
      ]
    : [
        canRead(item)
          ? { label: FILES.read, onSelect: () => openBook(item) }
          : canPreview(item) && { label: FILES.open, onSelect: () => void window.open(previewPath(item), '_blank', 'noopener') },
        canShelve && { label: SHELF.add, onSelect: () => void addToReading(item) },
        { label: FILES.download, onSelect: () => downloadItems([item]) },
        free && { label: FILES.addToVault, onSelect: () => void addToVault([item]) },
        { label: FILES.cite, onSelect: () => void copyCitation(item) },
        { label: FILES.copyLink, onSelect: () => void copyWithToast(itemLink(item), item.visibility === 'public' ? FILES.linkCopied : FILES.privateLinkCopied) },
        '-',
        manage && { label: FILES.rename, onSelect: () => setDialog('rename') },
        (manage || kept) && !editing && { label: FILES.edit, onSelect: () => navigate(`/me/items/${item.id}`) },
        info,
        checksum,
        '-',
        kept && { label: FILES.leave, onSelect: leave },
        viewer?.role === 'admin' && !!item.file.cover && { label: FILES.wrongCover, onSelect: () => void rejectCover(item) },
        manage && { label: visibilityLabel, onSelect: toggleVisibility },
        manage && { label: FILES.trash, onSelect: trash, destructive: true },
      ]

  const menu = <MoreMenu label={FILES.more(titleOf(item))} entries={entries} open={open} onOpenChange={setOpen} />

  const what = FILES.quoted(titleOf(item))
  const dialogs = (
    <>
      {dialog === 'rename' && <RenameDialog item={item} onClose={close} />}
      {dialog === 'info' && <InfoDialog item={item} onClose={close} />}
      {dialog === 'purge' && <ConfirmDialog title={FILES.purgeTitle(what)} text={FILES.purgeText} confirm={FILES.purge} onClose={close} onConfirm={() => purgeItems([item])} />}
    </>
  )

  return { menu, dialogs, rowProps, locked }
}

export function SelectBox({ item, selection }: { item: Item; selection: Selection }) {
  const range = useRef(false)
  return (
    <span className="file-select" onClickCapture={(event) => { range.current = event.shiftKey }}>
      <Checkbox checked={selection.has(item.id)} onChange={(on) => selection.pick(item, on, range.current)} label={FILES.select(titleOf(item))} size="sm" color="#0a6cff" />
    </span>
  )
}

type BarProps = { page: readonly Item[]; selection: Selection; trashed: boolean; onModerate?: (action: Moderation, list: Item[]) => Promise<void>; children?: ReactNode }

export function SelectionBar({ page, selection, trashed, onModerate, children }: BarProps) {
  const viewer = useStore(viewerOf)
  const [purging, setPurging] = useState(false)
  const wide = useWide()
  const { selected, clear } = selection
  const selecting = selected.length > 0
  const drop = useRef(clear)
  drop.current = clear
  useEffect(() => {
    if (!selecting) return
    const onKey = (event: globalThis.KeyboardEvent) => {
      if (event.key === 'Escape' && !event.defaultPrevented && !document.querySelector('[role="dialog"],[role="menu"]')) drop.current()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [selecting])
  const all = page.length > 0 && page.every((item) => selection.has(item.id))
  const usable = selected.filter((item) => !removedByAdmin(viewer, item))
  const then = (work: Promise<unknown>) => work.then(clear)
  const kept = onModerate ? [] : selected.filter(isKept)
  const own = selected.filter((item) => !kept.includes(item))
  const publish = () => then(onModerate ? onModerate('restore_public', own.filter((item) => item.visibility !== 'public')) : setItemsVisibility(own, 'public'))
  const unpublish = () => then(onModerate ? onModerate('unpublish', own.filter((item) => item.visibility === 'public')) : setItemsVisibility(own, 'private'))
  const entries: (MenuEntry | false)[] = trashed
    ? [
        { label: FILES.restore, onSelect: () => void then(restoreItems(usable)), disabled: !usable.length },
        { label: FILES.purge, onSelect: () => setPurging(true), destructive: true, disabled: !usable.length },
      ]
    : [
        own.length > 0 && { label: FILES.makePublic, onSelect: () => void publish() },
        own.length > 0 && { label: FILES.makePrivate, onSelect: () => void unpublish() },
        '-',
        kept.length > 0 && { label: FILES.leave, onSelect: () => void then(leaveItems(kept)) },
        own.length > 0 && { label: FILES.trash, onSelect: () => void then(onModerate ? onModerate('remove', own) : trashItems(own)), destructive: true },
      ]
  return (
    <div className="file-bar">
      <Checkbox checked={all} onChange={(on) => selection.set(page, on)} label={selecting ? FILES.selected(selected.length) : FILES.selectAll} size="sm" color="#0a6cff" />
      {!selecting ? children : (
        <div className="file-bar__actions" role="group" aria-label={FILES.selectionActions}>
          {!trashed && (wide
            ? <GlassButton size="md" icon={<DownloadIcon />} iconPosition="start" onClick={() => downloadItems(selected)}>{FILES.download}</GlassButton>
            : <GlassButton size="md" className="more" aria-label={FILES.download} onClick={() => downloadItems(selected)}><DownloadIcon /></GlassButton>)}
          <MoreMenu label={FILES.selectionActions} entries={entries} />
          <GlassButton size="md" className="more" aria-label={FILES.clearSelection} title={FILES.clearSelection} onClick={clear}><CloseIcon /></GlassButton>
        </div>
      )}
      {purging && <ConfirmDialog title={FILES.purgeTitle(FILES.items(usable.length))} text={FILES.purgeText} confirm={FILES.purge} onClose={() => setPurging(false)} onConfirm={() => then(purgeItems(usable))} />}
    </div>
  )
}
