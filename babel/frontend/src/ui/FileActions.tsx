import { useState, type FormEvent, type KeyboardEvent, type MouseEvent, type ReactNode } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import Checkbox from '@/components/liquid-glass/controls/Checkbox'
import { GlassDialog, GlassDialogClose, GlassDialogContent, GlassDialogDescription, GlassDialogFooter, GlassDialogTitle } from '@/components/liquid-glass/glass-dialog'
import { GlassDropdownMenu, GlassDropdownMenuContent, GlassDropdownMenuItem, GlassDropdownMenuSeparator } from '@/components/liquid-glass/glass-dropdown-menu'
import { GlassInput } from '@/components/liquid-glass/glass-input'
import { navigate } from '@/app/router'
import { toast } from '@/app/toast'
import { FILES } from '@/copy/files'
import {
  canManage, canPreview, copyWithToast, downloadItems, itemLink, previewPath, purgeItems, removedByAdmin, restoreItems,
  setItemsVisibility, splitFileName, titleOf, trashItems, type Selection,
} from '@/library/file-actions'
import { actions, formatSize, KIND_LABEL, useStore, userById, viewerOf, type Item } from '@/proto/store'
import { Facts, Stamp } from './kit'

export type Moderation = 'unpublish' | 'restore_public' | 'remove'
type Open = 'rename' | 'info' | 'trash' | 'purge' | null

const DESTRUCTIVE = 'bg-[#d0263d] text-white'
const PRIMARY = 'bg-neutral-900 text-white dark:bg-white dark:text-neutral-900'
const CONTROLS = 'a,button,input,textarea,select,label'

function ConfirmDialog({ title, text, confirm, onConfirm, onClose }: { title: string; text: string; confirm: string; onConfirm: () => void; onClose: () => void }) {
  return (
    <GlassDialog alert open onOpenChange={(open) => !open && onClose()}>
      <GlassDialogContent>
        <GlassDialogTitle>{title}</GlassDialogTitle>
        <GlassDialogDescription>{text}</GlassDialogDescription>
        <GlassDialogFooter>
          <GlassDialogClose>{FILES.cancel}</GlassDialogClose>
          <GlassDialogClose variant="solid" onClick={onConfirm}>{confirm}</GlassDialogClose>
        </GlassDialogFooter>
      </GlassDialogContent>
    </GlassDialog>
  )
}

function RenameDialog({ item, onClose }: { item: Item; onClose: () => void }) {
  const [{ base, suffix }] = useState(() => splitFileName(item.file.name))
  const [value, setValue] = useState(base)
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const save = async (event: FormEvent) => {
    event.preventDefault()
    if (!value.trim() || saving) return
    setSaving(true)
    try {
      await actions.renameItem(item.id, value.trim() + suffix)
      toast.success(FILES.renamed)
      onClose()
    } catch (failure) {
      setError((failure as Error).message)
      setSaving(false)
    }
  }
  return (
    <GlassDialog open onOpenChange={(open) => !open && onClose()}>
      <GlassDialogContent>
        <GlassDialogTitle>{FILES.renameTitle}</GlassDialogTitle>
        <GlassDialogDescription>{FILES.renameText(suffix)}</GlassDialogDescription>
        <form onSubmit={(event) => void save(event)} noValidate>
          <div className="file-rename">
            <GlassInput size="lg" name="file-name" aria-label={FILES.fileName} autoFocus autoComplete="off" spellCheck={false} value={value} onValueChange={(next: string) => { setValue(next); setError('') }} aria-invalid={!!error || undefined} className="w-full" />
            {suffix && <span className="file-rename__suffix">{suffix}</span>}
          </div>
          {error && <p className="fld__error" role="alert">{error}</p>}
          <GlassDialogFooter>
            <GlassDialogClose>{FILES.cancel}</GlassDialogClose>
            <GlassButton type="submit" material="tinted" className={PRIMARY} disabled={!value.trim() || saving}>{FILES.rename}</GlassButton>
          </GlassDialogFooter>
        </form>
      </GlassDialogContent>
    </GlassDialog>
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
    [labels.pages, item.file.pages ?? '—'],
    [labels.owner, owner && (owner.showOnPublic || canManage(viewer, item)) ? owner.displayName : 'A member'],
    [labels.visibility, item.visibility === 'public' ? 'Public' : 'Private'],
    [labels.uploaded, <Stamp at={item.createdAt} />],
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

type Options = { onModerate?: (action: Moderation) => void; onTrashed?: () => void }

export function useFileActions(item: Item, { onModerate, onTrashed }: Options = {}) {
  const viewer = useStore(viewerOf)
  const days = useStore((s) => s.settings.softDeleteDays)
  const [open, setOpen] = useState(false)
  const [dialog, setDialog] = useState<Open>(null)
  const trashed = item.deletedAt !== null
  const manage = canManage(viewer, item)
  const locked = trashed && removedByAdmin(viewer, item)
  const askTrash = () => (onModerate ? onModerate('remove') : setDialog('trash'))
  const close = () => setDialog(null)

  const toggleVisibility = () => {
    if (onModerate) onModerate(item.visibility === 'public' ? 'unpublish' : 'restore_public')
    else void setItemsVisibility([item], item.visibility === 'public' ? 'private' : 'public')
  }
  const visibilityLabel = item.visibility === 'public' ? FILES.makePrivate : onModerate ? FILES.restorePublic : FILES.makePublic

  const rowProps = {
    onContextMenu: (event: MouseEvent<HTMLElement>) => {
      const target = event.target as HTMLElement
      if (!event.currentTarget.contains(target) || target.closest(CONTROLS) || window.getSelection()?.toString()) return
      event.preventDefault()
      setOpen(true)
    },
    onKeyDown: (event: KeyboardEvent<HTMLElement>) => {
      const target = event.target as HTMLElement
      if (!manage || trashed || !event.currentTarget.contains(target) || target.closest('input[type="text"],textarea')) return
      if (event.key === 'F2') { event.preventDefault(); setDialog('rename') }
      else if (event.key === 'Delete') { event.preventDefault(); askTrash() }
    },
  }

  const entry = (label: string, onSelect: () => void, extra: { destructive?: boolean; disabled?: boolean } = {}) => (
    <GlassDropdownMenuItem key={label} onSelect={onSelect} {...extra}>{label}</GlassDropdownMenuItem>
  )
  const rule = (key: string) => <GlassDropdownMenuSeparator key={key} />
  const info = entry(FILES.info, () => setDialog('info'))
  const checksum = entry(FILES.checksum, () => void copyWithToast(item.file.sha256, FILES.checksumCopied))
  const entries = trashed
    ? [
        info,
        checksum,
        manage && rule('manage'),
        manage && entry(FILES.restore, () => void restoreItems([item]), { disabled: locked }),
        manage && entry(FILES.purge, () => setDialog('purge'), { destructive: true, disabled: locked }),
      ]
    : [
        canPreview(item) && entry(FILES.open, () => { window.open(previewPath(item), '_blank', 'noopener') }),
        entry(FILES.download, () => downloadItems([item])),
        entry(FILES.copyLink, () => void copyWithToast(itemLink(item), item.visibility === 'public' ? FILES.linkCopied : FILES.privateLinkCopied)),
        rule('file'),
        manage && entry(FILES.rename, () => setDialog('rename')),
        manage && entry(FILES.edit, () => navigate(`/me/items/${item.id}`)),
        info,
        checksum,
        manage && rule('share'),
        manage && entry(visibilityLabel, toggleVisibility),
        manage && rule('remove'),
        manage && entry(FILES.trash, askTrash, { destructive: true }),
      ]

  const menu = (trigger: ReactNode) => (
    <GlassDropdownMenu open={open} onOpenChange={(next: boolean) => setOpen(next)}>
      {trigger}
      <GlassDropdownMenuContent align="end" className="file-menu">{entries}</GlassDropdownMenuContent>
    </GlassDropdownMenu>
  )

  const what = FILES.quoted(titleOf(item))
  const dialogs = (
    <>
      {dialog === 'rename' && <RenameDialog item={item} onClose={close} />}
      {dialog === 'info' && <InfoDialog item={item} onClose={close} />}
      {dialog === 'trash' && <ConfirmDialog title={FILES.trashTitle(what)} text={FILES.trashText(days)} confirm={FILES.trash} onClose={close} onConfirm={() => void trashItems([item]).then(onTrashed)} />}
      {dialog === 'purge' && <ConfirmDialog title={FILES.purgeTitle(what)} text={FILES.purgeText} confirm={FILES.purge} onClose={close} onConfirm={() => void purgeItems([item])} />}
    </>
  )

  return { menu, dialogs, rowProps, locked }
}

export function SelectBox({ item, selection }: { item: Item; selection: Selection }) {
  return (
    <span className="file-select">
      <Checkbox checked={selection.has(item.id)} onChange={(on) => selection.set([item], on)} label={FILES.select(titleOf(item))} size="sm" color="#0a6cff" />
    </span>
  )
}

type BarProps = { page: readonly Item[]; selection: Selection; trashed: boolean; onModerate?: (action: Moderation, list: Item[]) => Promise<void> }

export function SelectionBar({ page, selection, trashed, onModerate }: BarProps) {
  const viewer = useStore(viewerOf)
  const days = useStore((s) => s.settings.softDeleteDays)
  const [dialog, setDialog] = useState<'trash' | 'purge' | null>(null)
  const { selected } = selection
  const all = page.length > 0 && page.every((item) => selection.has(item.id))
  const usable = selected.filter((item) => !removedByAdmin(viewer, item))
  const what = FILES.items(dialog === 'purge' ? usable.length : selected.length)
  const then = (work: Promise<unknown>) => void work.then(selection.clear)
  return (
    <div className="file-bar">
      <span className="file-select file-select--all">
        <Checkbox checked={all} onChange={(on) => selection.set(page, on)} label={FILES.selectAll} size="sm" color="#0a6cff" />
      </span>
      <p className="file-bar__count" role="status">{selected.length ? FILES.selected(selected.length) : FILES.selectAll}</p>
      {selected.length > 0 && (
        <div className="file-bar__actions" role="group" aria-label={FILES.selectionActions}>
          {!trashed && <GlassButton size="sm" onClick={() => downloadItems(selected)}>{FILES.download}</GlassButton>}
          {!trashed && !onModerate && <GlassButton size="sm" onClick={() => then(setItemsVisibility(selected, 'public'))}>{FILES.makePublic}</GlassButton>}
          {!trashed && !onModerate && <GlassButton size="sm" onClick={() => then(setItemsVisibility(selected, 'private'))}>{FILES.makePrivate}</GlassButton>}
          {!trashed && onModerate && <GlassButton size="sm" onClick={() => then(onModerate('restore_public', selected.filter((item) => item.visibility !== 'public')))}>{FILES.restorePublic}</GlassButton>}
          {!trashed && onModerate && <GlassButton size="sm" onClick={() => then(onModerate('unpublish', selected.filter((item) => item.visibility === 'public')))}>{FILES.makePrivate}</GlassButton>}
          {!trashed && <GlassButton size="sm" material="tinted" className={DESTRUCTIVE} onClick={() => setDialog('trash')}>{FILES.trash}</GlassButton>}
          {trashed && <GlassButton size="sm" disabled={!usable.length} onClick={() => then(restoreItems(usable))}>{FILES.restore}</GlassButton>}
          {trashed && <GlassButton size="sm" material="tinted" className={DESTRUCTIVE} disabled={!usable.length} onClick={() => setDialog('purge')}>{FILES.purge}</GlassButton>}
          <GlassButton size="sm" onClick={selection.clear}>{FILES.clearSelection}</GlassButton>
        </div>
      )}
      {dialog === 'trash' && <ConfirmDialog title={FILES.trashTitle(what)} text={FILES.trashText(days)} confirm={FILES.trash} onClose={() => setDialog(null)} onConfirm={() => then(onModerate ? onModerate('remove', selected) : trashItems(selected))} />}
      {dialog === 'purge' && <ConfirmDialog title={FILES.purgeTitle(what)} text={FILES.purgeText} confirm={FILES.purge} onClose={() => setDialog(null)} onConfirm={() => then(purgeItems(usable))} />}
    </div>
  )
}
