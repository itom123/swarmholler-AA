import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ChangeEvent, type CSSProperties, type HTMLAttributes, type ReactNode } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import Switch from '@/components/liquid-glass/controls/Switch'
import { A, navigate, useRoute } from '@/app/router'
import { toast } from '@/app/toast'
import { ARRIVAL } from '@/copy/arrival'
import { FILES } from '@/copy/files'
import { READER } from '@/copy/reader'
import { MB, memberFill } from '@/copy/member'
import { addToVault, canManage, canPreview, downloadPath, dropArrival, offerVault, previewPath, retryItem, setItemsVisibility, useSelection, type Selection } from '@/library/file-actions'
import { siteOf } from '@/library/agent-desk'
import { useFileDrop } from '@/library/file-drop'
import { filterArrivals } from '@/library/item-filter'
import { languageName } from '@/library/names'
import { usePaged } from '@/library/paging'
import { openBook, useCanRead, useReaderVersion } from '@/library/reader'
import { isConverted } from '@/library/found'
import { dismissUpload, uploadAll, useUploads } from '@/library/upload-queue'
import { canAdd, isKept, isMine, onTheWay, webAddress } from '@/library/user-library'
import { isBusy, WORKER_LOOK } from '@/library/worker-state'
import { actions, canSee, FORMATS, formatSize, KIND_LABEL, MiB, usedBytes, useStore, viewerOf, type Arrival, type Item, type ItemMeta, type Kind, type MetaField, type UploadError, type Visibility } from '@/proto/store'
import { ActionButton, SPINNER } from '@/ui/ActionButton'
import { ConfirmDialog } from '@/ui/ConfirmDialog'
import { SelectBox, SelectionBar, useFileActions } from '@/ui/FileActions'
import { useKeptFocus } from '@/ui/FoundActions'
import { GlassField } from '@/ui/GlassField'
import { GlassStrip } from '@/ui/GlassStrip'
import { BookIcon, ClearIcon, CloseIcon, DownloadIcon, ExternalIcon, FileIcon, PlusIcon, TrayIcon } from '@/ui/icons'
import { FinderRange, ItemFinder, NothingFound, useItemFinder } from '@/ui/ItemFinder'
import { Cover, Thumb } from '@/ui/Cover'
import { Chip, Empty, Facts, PageHead, Panel, Rows, Stamp, SuggestedMark, SwitchRow, TextArea, TextField, ValueRow, VisibilityChip } from '@/ui/kit'
import { ListPager } from '@/ui/ListPager'
import { MoreMenu } from '@/ui/MoreMenu'
import { ReadLink } from '@/ui/ReadLink'
import { Shelf } from '@/ui/Shelf'
import { INK } from '@/ui/tones'
import { useRetry } from '@/ui/useRetry'
import { moneyLeft } from '@/library/money'
import { NotFound } from '@/views/access'
import { AgentsPanel } from './agents'
import { Loupe, Recognition, useRecogniser } from './recogniser'
import './member.css'

type Picked = { name: string; size: number; raw: File }

let handoff: { file: Picked; kind: Kind } | null = null

const EMPTY_META: ItemMeta = { title: '', subtitle: '', authors: [], language: '', year: null, publisher: '', isbn: '', journalName: '', issn: '', volume: '', issue: '', pages: '', doi: '', abstract: '', keywords: [], subjects: [], description: '' }

const isEmpty = (value: unknown) => value === '' || value === null || value === undefined || (Array.isArray(value) && value.length === 0)
const commaList = (value: string) => value.split(',').map((part) => part.trim()).filter(Boolean)
const shownValue = (value: unknown) => (Array.isArray(value) ? value.join(', ') : String(value ?? ''))
const joined = (parts: (string | number | null | undefined | false)[]) => parts.filter(Boolean).join(' · ')

function mergeSuggestions(current: ItemMeta, item: Item | null, typed: ReadonlySet<MetaField>): ItemMeta {
  if (!item?.suggestion) return current
  const next = { ...current } as Record<string, unknown>
  for (const [field, value] of Object.entries(item.suggestion.fields)) if (!typed.has(field as MetaField) && isEmpty(next[field])) next[field] = value
  return next as ItemMeta
}

function uploadError(error: UploadError, maxMiB: number): string {
  if (error === 'too_large') return memberFill(MB.validation.tooLarge, { size: formatSize(maxMiB * MiB) })
  if (error === 'bad_type') return MB.validation.badType
  return MB.validation[error]
}

type EditorProps = { item: Item; kind: Kind; draft: Draft; suggestion?: Item['suggestion']; offer?: boolean }

function FieldEditor({ item, kind, draft, suggestion, offer = false }: EditorProps) {
  const { meta, typed, change } = draft
  const recogniser = useRecogniser(item, kind, draft)
  const fields = suggestion?.fields ?? {}
  const authors = meta.authors.length ? meta.authors : ['']
  const set = (field: MetaField, next: string | number | null | string[]) => change({ [field]: next })
  const differs = (field: MetaField) => !isEmpty(fields[field]) && !typed.has(field) && shownValue(fields[field]) !== shownValue(meta[field])
  const filled = (field: MetaField) => !offer && !isEmpty(fields[field]) && !typed.has(field)
  const use = (list: MetaField[]) => change(Object.fromEntries(list.map((field) => [field, fields[field]])))
  const waiting = offer ? (Object.keys(fields) as MetaField[]).filter(differs) : []
  const suggest = (field: MetaField) => waiting.includes(field) && (
    <button type="button" className="mb-suggest" onClick={() => use([field])}>
      <span aria-hidden>✦</span>{memberFill(MB.edit.use, { value: shownValue(fields[field]) })}
    </button>
  )
  const text = (field: MetaField, label: string, extra: { number?: boolean; list?: boolean; marked?: boolean; end?: ReactNode } = {}) => (
    <div className="mb-field" key={field}>
      <TextField
        label={label}
        name={field}
        type={extra.number ? 'number' : 'text'}
        value={shownValue(meta[field])}
        onChange={(value) => set(field, extra.number ? (value ? Number(value) : null) : extra.list ? commaList(value) : value)}
        placeholder={extra.list ? MB.fields.listExample : undefined}
        required={extra.marked}
        marked={extra.marked}
        suggested={filled(field)}
        end={extra.end}
      />
      {suggest(field)}
    </div>
  )
  const named = (label: string) => [text('title', label, { marked: true, end: <Loupe recogniser={recogniser} /> }), <Recognition key="known" recogniser={recogniser} />]
  const area = (field: MetaField, label: string) => (
    <div className="mb-field" key={field}>
      <TextArea label={label} name={field} value={shownValue(meta[field])} onChange={(value) => set(field, value)} rows={5} suggested={filled(field)} />
      {suggest(field)}
    </div>
  )
  const authorRows = (
    <div className="mb-field" key="authors">
      <div className="fld" role="group" aria-label={MB.fields.authors}>
        <span className="fld__label">{MB.fields.authors}{filled('authors') && <SuggestedMark />}</span>
        {authors.map((author, index) => (
          <div className="mb-author" key={index}>
            <GlassField size="lg" aria-label={memberFill(MB.common.authorNumber, { number: index + 1 })} value={author} onValueChange={(next: string) => set('authors', authors.map((name, i) => (i === index ? next : name)))} clearable={false} className="w-full min-w-0 !shrink" />
            {authors.length > 1 && <GlassButton size="lg" className="w-12 !px-0" aria-label={memberFill(MB.common.removeAuthor, { number: index + 1 })} onClick={() => set('authors', authors.filter((_, i) => i !== index))}><CloseIcon /></GlassButton>}
          </div>
        ))}
        <GlassButton size="md" className="justify-self-start" onClick={() => set('authors', [...authors, ''])}>{MB.common.addAuthor}</GlassButton>
      </div>
      {suggest('authors')}
    </div>
  )
  const book = [
    ...named(MB.fields.title),
    text('subtitle', MB.fields.subtitle),
    authorRows,
    <div className="mb-fields__row" key="row">{text('language', MB.fields.language)}{text('year', MB.fields.year, { number: true })}</div>,
    <div className="mb-fields__row" key="row-2">{text('publisher', MB.fields.publisher)}{text('isbn', MB.fields.isbn)}</div>,
    text('subjects', MB.fields.subjects, { list: true }),
    area('description', MB.fields.description),
  ]
  const journal = [
    ...named(MB.fields.articleTitle),
    authorRows,
    text('journalName', MB.fields.journalName),
    <div className="mb-fields__row" key="row">{text('language', MB.fields.language)}{text('year', MB.fields.year, { number: true })}</div>,
    <div className="mb-fields__row mb-fields__row--three" key="row-2">{text('volume', MB.fields.volume)}{text('issue', MB.fields.issue)}{text('pages', MB.fields.pages)}</div>,
    <div className="mb-fields__row" key="row-3">{text('doi', MB.fields.doi)}{text('issn', MB.fields.issn)}</div>,
    text('keywords', MB.fields.keywords, { list: true }),
    area('abstract', MB.fields.abstract),
  ]
  return (
    <div className="mb-fields">
      {waiting.length > 1 && <GlassButton size="md" className="justify-self-start" icon={<span aria-hidden>✦</span>} iconPosition="start" onClick={() => use(waiting)}>{MB.common.acceptAll}</GlassButton>}
      {kind === 'journal' ? journal : book}
    </div>
  )
}

const VISIBILITIES = (['private', 'public'] as const).map((value) => ({ value, label: <span title={MB.visibility[value]}>{MB.common[value]}</span> }))

function VisibilityChoice({ visibility, onChange }: { visibility: Visibility; onChange: (value: Visibility) => void }) {
  return <div className="mb-visibility"><GlassStrip aria-label={MB.visibility.label} value={visibility} onValueChange={onChange} size="lg" options={VISIBILITIES} /></div>
}

function KindChoice({ kind, ext, onChange }: { kind: Kind; ext?: string; onChange: (value: Kind) => void }) {
  const kinds = (['book', 'journal'] as const).filter((option) => !ext || FORMATS[option].includes(ext))
  if (kinds.length < 2 || (kind !== 'book' && kind !== 'journal')) return null
  return <GlassStrip aria-label={MB.upload.kindLabel} value={kind} onValueChange={onChange} options={kinds.map((option) => ({ value: option, label: MB.upload[option] }))} size="md" />
}

function StateChip({ item }: { item: Item }) {
  const { state, progress } = item.job
  if (state === 'succeeded') return null
  const look = WORKER_LOOK[state]
  return <Chip tone={look.tone} dot>{state === 'extracting' || state === 'enriching' ? `${look.label} ${progress}%` : look.label}</Chip>
}

function WorkerStatus({ item }: { item: Item }) {
  const online = useStore((s) => s.worker.online)
  const { state, errorCode } = item.job
  if (state === 'succeeded') return null
  const detail = isBusy(state) ? (online ? '' : MB.worker.offline) : state === 'failed' ? MB.worker.errors[errorCode as keyof typeof MB.worker.errors] ?? MB.worker.failed : ''
  return (
    <div className="mb-worker" aria-live="polite">
      <StateChip item={item} />
      {detail && <span>{detail}</span>}
      {state === 'failed' && <GlassButton size="md" onClick={() => void retryItem(item)}>{MB.worker.retry}</GlassButton>}
    </div>
  )
}

function UploadDrop({ kind, onFile, error }: { kind: Kind; onFile: (file: Picked) => void; error?: string | null }) {
  const maxMiB = useStore((s) => s.settings.maxFileMiB)
  const input = useRef<HTMLInputElement>(null)
  const take = (files: File[]) => {
    const [file] = files
    if (files.length === 1) onFile({ name: file.name, size: file.size, raw: file })
    if (files.length < 2) return
    void uploadAll(files, kind).then((sent) => { if (sent) toast.success(FILES.uploaded(sent)) })
    navigate('/me')
  }
  const dragging = useFileDrop(true, take)
  return (
    <>
      <div className="mb-drop" data-error={error ? '' : undefined} data-active={dragging ? 'true' : undefined}>
        <FileIcon className="mb-drop__icon" />
        <GlassButton size="lg" onClick={() => input.current?.click()}>{MB.upload.choose}</GlassButton>
        <p className="mb-drop__limits">{memberFill(MB.upload.limits, { formats: kind === 'journal' ? MB.upload.formatsJournal : MB.upload.formatsBook, size: formatSize(maxMiB * MiB) })}</p>
        {error && <p className="fld__error" role="alert">{error}</p>}
        <input ref={input} className="visually-hidden" type="file" multiple tabIndex={-1} accept={FORMATS[kind].map((ext) => `.${ext}`).join(',')} onChange={(event: ChangeEvent<HTMLInputElement>) => { take(Array.from(event.target.files ?? [])); event.target.value = '' }} aria-label={MB.upload.fileInputLabel} />
      </div>
      {dragging && <div className="mb-drop-overlay" aria-hidden><div className="mb-drop-overlay__frame"><FileIcon /><strong>{MB.upload.drop}</strong></div></div>}
    </>
  )
}

function Meter({ label, share, ...rest }: { label: string; share: number | null } & HTMLAttributes<HTMLSpanElement>) {
  const known = share !== null
  return (
    <span className="meter" role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={known ? Math.round(share * 100) : undefined} data-mode={known ? undefined : 'indeterminate'} style={{ '--p': share ?? 0 } as CSSProperties} {...rest}>
      <span key={`${known}`} className="meter__fill" />
    </span>
  )
}

function UploadQueue() {
  const uploads = useUploads()
  const maxMiB = useStore((s) => s.settings.maxFileMiB)
  if (!uploads.length) return null
  return (
    <ul className="mb-queue">
      {uploads.map(({ id, name, progress, error }) => (
        <li key={id}>
          <span className="mb-queue__name">{name}</span>
          {error ? (
            <>
              <span className="fld__error">{uploadError(error, maxMiB)}</span>
              <button type="button" className="field-clear" aria-label={memberFill(MB.upload.dismiss, { name })} onClick={() => dismissUpload(id)}><ClearIcon /></button>
            </>
          ) : (
            <Meter label={name} share={progress / 100} />
          )}
        </li>
      ))}
    </ul>
  )
}

type Shown = 'all' | Visibility | 'trash'

export function ProfileHome() {
  const viewer = useStore(viewerOf)
  const items = useStore((s) => s.items)
  const arrivals = useStore((s) => s.arrivals)
  const quota = useStore((s) => s.settings.quotaGiB)
  const deep = useStore((s) => s.deepIndex)
  const route = useRoute()
  const [kind, setKind] = useState<Kind>('book')
  const [filter, setFilter] = useState<Shown>('all')
  const [passwordOpen, setPasswordOpen] = useState(false)
  const inTrash = filter === 'trash'
  const source = useMemo(() => items
    .filter((item) => isMine(item, viewer?.id ?? null) && (item.deletedAt !== null) === inTrash)
    .map((item) => ({ ...item, createdAt: item.keptAt ?? item.createdAt })), [items, viewer?.id, inTrash])
  const shown = useMemo(() => source.filter((item) => inTrash || filter === 'all' || item.visibility === filter), [source, filter, inTrash])
  const finder = useItemFinder(shown, { resetKey: filter })
  const { paged } = finder
  const selection = useSelection(finder.results)
  const coming = useMemo(() => (filter === 'all' || filter === 'private' ? filterArrivals(onTheWay(arrivals), finder.filter) : []), [arrivals, filter, finder.filter])
  const asked = route.query.get('focus') ?? location.hash.slice(1)
  const focus = asked === 'uploads' ? 'vault' : asked
  useEffect(() => { if (focus) document.getElementById(focus)?.scrollIntoView({ block: 'start' }) }, [focus, route.query])
  if (!viewer) return null
  const used = formatSize(usedBytes(items, viewer.id))
  return (
    <>
      <PageHead title={MB.profile.title} />
      <Panel title={MB.profile.add} actions={<KindChoice kind={kind} onChange={setKind} />}>
        <UploadDrop kind={kind} onFile={(file) => { handoff = { file, kind }; navigate(`/me/upload?kind=${kind}`) }} />
        <UploadQueue />
      </Panel>
      <Panel
        id="vault"
        title={MB.profile.vault}
        actions={(
          <GlassStrip
            className="glass-strip--fill"
            aria-label={MB.profile.vaultFilter}
            value={filter}
            onValueChange={(next: Shown) => { setFilter(next); selection.clear() }}
            options={[{ value: 'all', label: MB.profile.all }, { value: 'public', label: MB.common.public }, { value: 'private', label: MB.common.private }, { value: 'trash', label: FILES.trashTab }]}
            size="md"
          />
        )}
      >
        {shown.length > 0 && <ItemFinder finder={finder} label={MB.profile.searchVault} />}
        {paged.total || coming.length ? (
          <div data-paged="">
            {paged.total > 0 && <SelectionBar page={paged.items} selection={selection} trashed={inTrash}><FinderRange finder={finder} /></SelectionBar>}
            <ul className="mb-items">
              {paged.page === 1 && coming.map((arrival) => <ArrivalRow key={arrival.id} arrival={arrival} />)}
              {paged.items.map((item) => <VaultRow key={item.id} item={item} selection={selection} />)}
            </ul>
            <ListPager page={paged.page} pages={paged.pages} step={paged.step} label={MB.profile.vaultPages} />
          </div>
        ) : <NothingFound finder={finder} empty={inTrash ? FILES.trashEmpty : MB.profile.empty} />}
      </Panel>
      <Panel id="account" title={MB.profile.account} actions={<GlassButton size="md" onClick={() => setPasswordOpen(true)}>{MB.profile.changePassword}</GlassButton>}>
        <Rows>
          <ValueRow label={MB.profile.name}>{viewer.displayName}</ValueRow>
          <ValueRow label={MB.profile.username}>{viewer.username}</ValueRow>
          <ValueRow label={MB.profile.email}>{viewer.email}</ValueRow>
          <ValueRow label={MB.profile.storage}>{memberFill(MB.profile.storageUsed, { used, quota: `${quota}\u00a0GB` })}</ValueRow>
          {deep?.enabled && <ValueRow label={MB.profile.deepIndex}>{memberFill(MB.profile.deepLeft, { left: moneyLeft(deep.left), limit: moneyLeft(deep.limit) })}</ValueRow>}
          <SwitchRow label={MB.profile.publicName} checked={viewer.showOnPublic} onChange={(checked) => void actions.updateProfile({ showOnPublic: checked })} />
        </Rows>
      </Panel>
      <AgentsPanel viewerId={viewer.id} />
      {passwordOpen && <PasswordDialog onClose={() => setPasswordOpen(false)} />}
    </>
  )
}

function ArrivalRow({ arrival }: { arrival: Arrival }) {
  const { id, title, authors, kind, share, error } = arrival
  const failed = arrival.state === 'failed'
  const canRead = useReaderVersion() !== null
  const { retry, question } = useRetry()
  const box = useKeptFocus<HTMLLIElement>(arrival.state)
  useLayoutEffect(() => () => {
    if (box.ref.current?.contains(document.activeElement)) requestAnimationFrame(() => document.querySelector<HTMLElement>(`li:has([data-cover="${id}"]) .more`)?.focus())
  }, [box.ref, id])
  return (
    <li className="mb-item" data-state={arrival.state} {...box}>
      <span className="mb-item__box" />
      <Thumb book={arrival} />
      <div className="mb-item__main">
        <h3 className="mb-item__title">{canRead ? <ReadLink item={arrival} data-row="">{title}</ReadLink> : title}</h3>
        <p className="mb-item__by" role="status">{failed ? ARRIVAL[error ?? 'unavailable'] : joined([authors.join(', '), KIND_LABEL[kind] ?? kind])}</p>
      </div>
      <div className="mb-item__tools">
        {failed ? <GlassButton size="sm" onClick={() => retry(arrival)} data-main="">{MB.arrival.again}</GlassButton> : <Meter label={title} share={share} tabIndex={-1} data-main="" />}
      </div>
      <div className="mb-item__more">
        {failed
          ? <button type="button" className="field-clear" aria-label={memberFill(MB.arrival.remove, { title })} onClick={() => dropArrival(arrival)}><ClearIcon /></button>
          : <MoreMenu label={FILES.more(title)} entries={[canRead && { label: MB.arrival.read, onSelect: () => openBook(arrival) }, { label: MB.arrival.cancel, onSelect: () => dropArrival(arrival), destructive: true }]} />}
      </div>
      {question}
    </li>
  )
}

function VaultRow({ item, selection }: { item: Item; selection: Selection }) {
  const { visibility } = item
  const files = useFileActions(item)
  const trashed = item.deletedAt !== null
  const other = visibility === 'public' ? MB.common.private : MB.common.public
  const source = webAddress(item)
  return (
    <li className="mb-item" data-selected={selection.has(item.id) || undefined} {...files.rowProps}>
      <SelectBox item={item} selection={selection} />
      <Thumb book={item} />
      <div className="mb-item__main">
        <h3 className="mb-item__title">{trashed ? item.meta.title : <A data-row="" to={`/item/${item.id}`}>{item.meta.title}</A>}</h3>
        <p className="mb-item__by">
          {trashed
            ? <>{FILES.labels.deleted} <Stamp at={item.deletedAt} />{item.purgeAfter ? <> · {FILES.purgesOn} <Stamp at={item.purgeAfter} /></> : null}{files.locked ? ` · ${FILES.removedByAdmin}` : ''}</>
            : joined([item.meta.authors.join(', '), source ? item.meta.journalName || siteOf(source) : KIND_LABEL[item.kind] ?? item.kind, item.meta.year])}
        </p>
      </div>
      {!trashed && (
        <div className="mb-item__tools">
          <StateChip item={item} />
          <span className="mb-item__share">
            <VisibilityChip visibility={visibility} />
            {!isKept(item) && !webAddress(item) && <Switch checked={visibility === 'public'} onChange={(next) => void setItemsVisibility([item], next ? 'public' : 'private')} label={memberFill(MB.profile.visibilityLabel, { title: item.meta.title, visibility: other.toLowerCase() })} color="#0a6cff" size="sm" />}
          </span>
        </div>
      )}
      <div className="mb-item__more">{files.menu}{files.dialogs}</div>
    </li>
  )
}

function useDraft(item: Item | null) {
  const [edits, setEdits] = useState<Partial<ItemMeta>>({})
  const typed = useMemo<ReadonlySet<MetaField>>(() => new Set(Object.keys(edits) as MetaField[]), [edits])
  const meta = useMemo(() => mergeSuggestions({ ...(item?.meta ?? EMPTY_META), ...edits }, item, typed), [edits, item, typed])
  const change = (patch: Partial<ItemMeta>) => setEdits((current) => ({ ...current, ...patch }))
  return { meta, typed, change }
}

type Draft = ReturnType<typeof useDraft>

function readyToSave(meta: ItemMeta): ItemMeta {
  if (!meta.title.trim()) {
    toast.error(MB.upload.titleRequired)
    throw new Error('title')
  }
  return { ...meta, authors: meta.authors.map((name) => name.trim()).filter(Boolean) }
}

export function UploadPage() {
  const route = useRoute()
  const maxMiB = useStore((s) => s.settings.maxFileMiB)
  const items = useStore((s) => s.items)
  const [chosenKind, setKind] = useState<Kind | null>(null)
  const [file, setFile] = useState<Picked | null>(handoff?.file ?? null)
  const [error, setError] = useState<string | null>(null)
  const [progress, setProgress] = useState(0)
  const [created, setCreated] = useState<Item | null>(null)
  const item = (created && items.find((candidate) => candidate.id === created.id)) ?? created
  const kind = chosenKind ?? item?.kind ?? (route.query.get('kind') === 'journal' ? 'journal' : 'book')
  const [visibility, setVisibility] = useState<Visibility>('private')
  const [discarding, setDiscarding] = useState(false)
  const draft = useDraft(item)

  const accept = async (chosen: Picked, uploadKind: Kind) => {
    setFile(chosen)
    setError(null)
    setProgress(0)
    const result = await actions.upload({ kind: uploadKind, file: chosen }, setProgress)
    if (!result.ok) {
      setFile(null)
      setError(uploadError(result.error, maxMiB))
      return
    }
    if (!isKept(result.item)) return setCreated(result.item)
    toast.success(FILES.added(1))
    navigate(`/item/${result.item.id}`, { replace: true })
  }

  useEffect(() => {
    const chosen = handoff
    handoff = null
    if (chosen) void accept(chosen.file, chosen.kind)
  }, [])

  const save = async () => {
    if (!item) return
    await actions.updateItem(item.id, readyToSave(draft.meta), kind)
    if (visibility !== item.visibility) await actions.setVisibility(item.id, visibility)
    toast.success(visibility === 'public' ? MB.toast.published : MB.toast.saved)
    navigate('/me')
  }

  const discard = async () => {
    if (item) await actions.deleteItem(item.id)
    toast(MB.toast.discarded)
    navigate('/me')
  }

  return (
    <>
      <PageHead title={MB.upload.title} />
      <Panel>
        <div className="mb-kind"><KindChoice kind={kind} ext={item?.file.ext} onChange={setKind} /></div>
        {!item && !file && <UploadDrop kind={kind} onFile={(chosen) => void accept(chosen, kind)} error={error} />}
        {!item && file && <UploadProgress file={file} value={progress} />}
        {item && (
          <>
            <Editor item={item} kind={kind} draft={draft} file={file} />
            <div className="mb-actions">
              <VisibilityChoice visibility={visibility} onChange={setVisibility} />
              <GlassButton size="lg" onClick={() => setDiscarding(true)}>{MB.common.cancel}</GlassButton>
              <ActionButton size="lg" material="tinted" className={INK} onAction={save} pendingLabel={MB.upload.saving} successLabel={MB.upload.saved} errorLabel={MB.edit.notSaved}>{visibility === 'public' ? MB.upload.publish : MB.upload.save}</ActionButton>
            </div>
          </>
        )}
      </Panel>
      {discarding && <ConfirmDialog title={MB.upload.discard} confirm={MB.upload.discardConfirm} onConfirm={discard} onClose={() => setDiscarding(false)} />}
    </>
  )
}

function UploadProgress({ file, value }: { file: Picked; value: number }) {
  return (
    <div className="mb-progress">
      <span className="mb-progress__name">{file.name}</span>
      <span className="mb-progress__value">{value}%</span>
      <div className="meter" role="progressbar" aria-label={MB.upload.progressLabel} aria-valuemin={0} aria-valuemax={100} aria-valuenow={value} style={{ '--p': value / 100 } as CSSProperties}><span className="meter__fill" /></div>
    </div>
  )
}

function Editor({ item, kind, draft, file, offer }: { item: Item; kind: Kind; draft: Draft; file?: Picked | null; offer?: boolean }) {
  return (
    <div className="mb-editor">
      <div className="mb-editor__cover">
        <Cover book={item} sizes="126px" />
        <span className="mb-editor__file">{file?.name ?? item.file.name}</span>
        <WorkerStatus item={item} />
      </div>
      <FieldEditor item={item} kind={kind} draft={draft} suggestion={item.suggestion} offer={offer} />
    </div>
  )
}

export function ItemEditPage({ id }: { id: string }) {
  const item = useStore((s) => s.items.find((candidate) => candidate.id === id))
  const viewer = useStore(viewerOf)
  if (!item || item.deletedAt) return <NotFound />
  if (canManage(viewer, item)) return <ItemEditor item={item} />
  return isKept(item) ? <KeptEditor item={item} /> : <NotFound />
}

function KeptEditor({ item }: { item: Item }) {
  const plain = useMemo(() => ({ ...item, suggestion: null }), [item])
  const draft = useDraft(plain)
  const files = useFileActions(item, { editing: true })
  const save = async () => {
    const meta = readyToSave(draft.meta)
    await actions.updateKept(item.id, Object.fromEntries([...draft.typed].map((field) => [field, meta[field]])))
    toast.success(MB.toast.saved)
    navigate(`/item/${item.id}`)
  }
  return (
    <>
      <PageHead title={MB.edit.title} aside={files.menu} />
      <Panel>
        <Editor item={plain} kind={item.kind} draft={draft} />
        <div className="mb-actions">
          <GlassButton size="lg" onClick={() => navigate(`/item/${item.id}`)}>{MB.common.cancel}</GlassButton>
          <ActionButton size="lg" material="tinted" className={INK} onAction={save} pendingLabel={MB.upload.saving} successLabel={MB.upload.saved} errorLabel={MB.edit.notSaved}>{MB.edit.save}</ActionButton>
        </div>
      </Panel>
      {files.dialogs}
    </>
  )
}

function ItemEditor({ item }: { item: Item }) {
  const [chosenKind, setKind] = useState<Kind | null>(null)
  const kind = chosenKind ?? item.kind
  const [visibility, setVisibility] = useState(item.visibility)
  const draft = useDraft(item)
  const files = useFileActions(item, { onTrashed: () => navigate('/me'), editing: true })
  const save = async () => {
    await actions.updateItem(item.id, readyToSave(draft.meta), kind)
    if (visibility !== item.visibility) await actions.setVisibility(item.id, visibility)
    toast.success(MB.toast.saved)
    navigate(`/item/${item.id}`)
  }
  return (
    <>
      <PageHead title={MB.edit.title} aside={files.menu} />
      <Panel>
        <div className="mb-kind"><KindChoice kind={kind} ext={item.file.ext} onChange={setKind} /></div>
        <Editor item={item} kind={kind} draft={draft} offer />
        <div className="mb-actions">
          {!webAddress(item) && <VisibilityChoice visibility={visibility} onChange={setVisibility} />}
          <GlassButton size="lg" onClick={() => navigate(`/item/${item.id}`)}>{MB.common.cancel}</GlassButton>
          <ActionButton size="lg" material="tinted" className={INK} onAction={save} pendingLabel={MB.upload.saving} successLabel={MB.upload.saved} errorLabel={MB.edit.notSaved}>{MB.edit.save}</ActionButton>
        </div>
      </Panel>
      {files.dialogs}
    </>
  )
}

export function ItemPage({ id }: { id: string }) {
  const state = useStore((s) => s)
  const item = state.items.find((candidate) => candidate.id === id)
  return canSee(state, item) ? <ItemView item={item} /> : <NotFound />
}

const HERO = '(max-width: 639px) 200px, 232px'

function useOwnCopy(item: Item): boolean {
  const viewerId = useStore((s) => s.viewerId)
  const free = useStore((s) => canAdd(item, s.items, s.viewerId))
  const own = useStore((s) => s.items.find((other) => isMine(other, viewerId) && other.deletedAt === null && other.file.sha256 === item.file.sha256)?.id)
  const wasFree = useRef<string | null>(null)
  useEffect(() => {
    if (free) wasFree.current = item.id
    else if (own && own !== item.id && wasFree.current === item.id) navigate(`/item/${own}`, { replace: true, keep: true })
  }, [free, own, item.id])
  return free
}

function ItemView({ item }: { item: Item }) {
  const viewer = useStore(viewerOf)
  const free = useOwnCopy(item)
  const owner = useStore((s) => s.users.find((user) => user.id === item.ownerId))
  const files = useFileActions(item, { onTrashed: () => navigate('/me') })
  const readable = useCanRead()(item)
  const coming = useReaderVersion() !== null && isConverted(item.file.ext) && isBusy(item.job.state)
  const opens = readable || canPreview(item)
  const { meta } = item
  const journal = item.kind === 'journal'
  const source = webAddress(item)
  const about = journal ? meta.abstract : meta.description
  const tags = [...meta.subjects, ...meta.keywords]
  const named = owner && (owner.showOnPublic || viewer?.id === owner.id || viewer?.role === 'admin')
  const facts: [string, ReactNode][] = [
    [MB.common.format, item.file.ext.toUpperCase()],
    [MB.common.size, formatSize(item.file.size)],
    [MB.common.pages, item.file.pages],
    [MB.common.added, <Stamp at={item.createdAt} />],
    [MB.common.sharedBy, named ? <A to={`/u/${owner.username}`}>{owner.displayName}</A> : MB.common.member],
  ]
  const issue: [string, ReactNode][] = !journal ? [] : [
    source ? [MB.fields.website, <a className="quiet-link" href={source} target="_blank" rel="noopener noreferrer">{meta.journalName || siteOf(source)}<ExternalIcon /></a>] : [MB.fields.journalName, meta.journalName],
    [MB.fields.volume, meta.volume],
    [MB.fields.issue, meta.issue],
    [MB.fields.pages, meta.pages],
    [MB.fields.doi, meta.doi && <a className="quiet-link" href={`https://doi.org/${meta.doi}`} target="_blank" rel="noopener noreferrer">{meta.doi}<ExternalIcon /></a>],
  ]
  const known = (rows: [string, ReactNode][]) => rows.filter(([, value]) => value)
  return (
    <>
      <PageHead title={meta.title} byline={joined([meta.authors.join(', '), meta.year, languageName(meta.language)])} aside={item.visibility === 'private' && <VisibilityChip visibility="private" />} />
      <Panel>
        <div className="mb-hero" {...files.rowProps}>
          <div className="mb-hero__cover">{readable ? <Cover as={ReadLink} item={item} book={item} sizes={HERO} eager aria-label={READER.read(meta.title)} /> : <Cover book={item} sizes={HERO} eager />}</div>
          <div className="mb-hero__facts">
            <Facts rows={known(facts)} />
            <div className="mb-hero__acts">
              {opens && <GlassButton asChild size="lg" material="tinted" className={INK} icon={<BookIcon />} iconPosition="start">{readable ? <ReadLink item={item}>{MB.item.read}</ReadLink> : <a href={previewPath(item)} target="_blank" rel="noopener">{MB.item.open}</a>}</GlassButton>}
              {coming && <GlassButton size="lg" material="tinted" className={INK} icon={SPINNER} iconPosition="start" aria-disabled="true" aria-busy="true">{MB.item.read}</GlassButton>}
              <GlassButton asChild size="lg" {...(!opens && !coming && { material: 'tinted', className: INK })} icon={<DownloadIcon />} iconPosition="start"><a href={downloadPath(item)} onClick={() => offerVault([item])}>{MB.item.download}</a></GlassButton>
              {free && <GlassButton size="lg" icon={<PlusIcon />} iconPosition="start" onClick={() => void addToVault([item])}>{FILES.addToVault}</GlassButton>}
              {files.menu}
            </div>
          </div>
        </div>
      </Panel>
      {(about || tags.length > 0 || known(issue).length > 0) && (
        <Panel title={MB.item.about}>
          <div className="mb-about">
            {about && <p>{about}</p>}
            {known(issue).length > 0 && <Facts rows={known(issue)} />}
            {tags.length > 0 && <div className="chips">{tags.map((tag) => <Chip key={tag}>{tag}</Chip>)}</div>}
          </div>
        </Panel>
      )}
      {files.dialogs}
    </>
  )
}

export function PublicShelf({ handle }: { handle: string }) {
  const user = useStore((s) => s.users.find((candidate) => candidate.username.toLowerCase() === handle.toLowerCase()))
  const all = useStore((s) => s.items)
  const items = useMemo(() => all.filter((item) => item.ownerId === user?.id && item.visibility === 'public' && item.deletedAt === null), [all, user?.id])
  const shelf = usePaged(items, handle)
  if (!user || user.status === 'suspended' || !user.showOnPublic) return <NotFound />
  return (
    <>
      <PageHead title={user.displayName} />
      <Panel>
        {items.length ? (
          <div data-paged="">
            <Shelf items={shelf.items} whole />
            <ListPager page={shelf.page} pages={shelf.pages} step={shelf.step} label="Shelf pages" />
          </div>
        ) : <Empty icon={<TrayIcon className="size-6" />} title={MB.shelf.empty} />}
      </Panel>
    </>
  )
}

function PasswordDialog({ onClose }: { onClose: () => void }) {
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [confirm, setConfirm] = useState('')
  const [error, setError] = useState<{ field: 'current' | 'next' | 'confirm'; text: string } | null>(null)
  const refuse = (field: 'current' | 'next' | 'confirm', text: string) => {
    setError({ field, text })
    return new Error(field)
  }
  const save = async () => {
    if (!current) throw refuse('current', MB.account.currentRequired)
    if (next.length < 12) throw refuse('next', MB.account.weak)
    if (next !== confirm) throw refuse('confirm', MB.account.mismatch)
    const result = await actions.changePassword(current, next)
    if (!result.ok) throw result.error === 'weak_password' ? refuse('next', MB.account.weak) : refuse('current', MB.account.wrong)
    toast.success(MB.account.changed)
  }
  const errorOf = (field: string) => (error?.field === field ? error.text : null)
  return (
    <ConfirmDialog form title={MB.account.title} confirm={MB.account.save} onConfirm={save} onClose={onClose}>
      <TextField label={MB.account.current} name="current-password" type="password" value={current} onChange={setCurrent} autoComplete="current-password" error={errorOf('current')} />
      <TextField label={MB.account.next} name="new-password" type="password" value={next} onChange={setNext} autoComplete="new-password" placeholder={MB.account.rule} error={errorOf('next')} />
      <TextField label={MB.account.confirm} name="confirm-password" type="password" value={confirm} onChange={setConfirm} autoComplete="new-password" error={errorOf('confirm')} />
    </ConfirmDialog>
  )
}
