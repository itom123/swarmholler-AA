import { useEffect, useMemo, useRef, useState, type ChangeEvent, type ReactNode } from 'react'
import { GlassActionButton, GlassButton } from '@/components/liquid-glass'
import { GlassDropdownMenuTrigger } from '@/components/liquid-glass/glass-dropdown-menu'
import { GlassDialog, GlassDialogClose, GlassDialogContent, GlassDialogDescription, GlassDialogFooter, GlassDialogTitle } from '@/components/liquid-glass/glass-dialog'
import { GlassInput } from '@/components/liquid-glass/glass-input'
import { GlassTabs } from '@/components/liquid-glass/glass-tabs'
import Switch from '@/components/liquid-glass/controls/Switch'
import { A, navigate, useRoute } from '@/app/router'
import { toast } from '@/app/toast'
import { actions, canSee, FORMATS, formatSize, greeting, KIND_LABEL, MiB, type Item, type ItemMeta, type Kind, type MetaField, type UploadError, type Visibility, type WorkerState, usedBytes, useStore, viewerOf } from '@/proto/store'
import { Avatar, Chip, Empty, Facts, Monogram, Narrow, Notice, PageHead, Panel, Stamp, TextArea, TextField } from '@/ui/kit'
import { ExternalIcon, CopyIcon, DownloadIcon, FileIcon, TrayIcon } from '@/ui/icons'
import { MB, memberFill } from '@/copy/member'
import { NotFound } from '@/views/access'
import { useFileDrop } from '@/library/file-drop'
import { FILES } from '@/copy/files'
import { copyWithToast, downloadItems, trashItems, useSelection, type Selection } from '@/library/file-actions'
import { SelectBox, SelectionBar, useFileActions } from '@/ui/FileActions'
import { dayStamp, monthStamp } from '@/library/time'
import { usePaged } from '@/library/paging'
import { ItemFinder, useItemFinder } from '@/ui/ItemFinder'
import { ListPager } from '@/ui/ListPager'
import './member.css'

const DRAFT_KEY = '__babel_member_upload_file__'
let handoff: { file: { name: string; size: number; raw?: File }; kind?: Kind } | null = null

const titleFor = (kind: Kind) => (kind === 'journal' ? MB.fields.articleTitle : MB.fields.title)
const visibilityText = (visibility: Visibility) => (visibility === 'public' ? MB.common.public : MB.common.private)
const workerLabel = (state: WorkerState) => state === 'succeeded' ? MB.worker.ready : state === 'needs_review' ? MB.worker.review : state === 'failed' ? MB.worker.failed : MB.worker.reading
const workerTone = (state: WorkerState): 'neutral' | 'good' | 'warn' | 'crit' => state === 'succeeded' ? 'good' : state === 'needs_review' ? 'warn' : state === 'failed' ? 'crit' : 'neutral'
const workerDetail = (item: Item, online: boolean) => {
  if (!online && (item.job.state === 'queued' || item.job.state === 'extracting' || item.job.state === 'enriching')) return MB.worker.offline
  if (item.job.state === 'queued') return MB.worker.queued
  if (item.job.state === 'extracting') return MB.worker.extracting
  if (item.job.state === 'enriching') return MB.worker.enriching
  if (item.job.state === 'succeeded') return MB.worker.succeeded
  if (item.job.state === 'needs_review') return MB.worker.needsReview
  return MB.worker.errors[item.job.errorCode as keyof typeof MB.worker.errors] ?? MB.worker.failedDefault
}
const fieldEmpty = (value: unknown) => value === '' || value === null || (Array.isArray(value) && value.length === 0)
const commaList = (value: string) => value.split(',').map((part) => part.trim()).filter(Boolean)
const listText = (value: string[]) => value.join(', ')
const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

function FieldEditor({ kind, meta, setMeta, typed, setTyped, suggestions, showSuggested = false }: { kind: Kind; meta: ItemMeta; setMeta: (patch: Partial<ItemMeta>) => void; typed: Set<MetaField>; setTyped: (field: MetaField) => void; suggestions?: Item['suggestion']; showSuggested?: boolean }) {
  const value = (field: MetaField) => String(meta[field] ?? '')
  const set = (field: MetaField, next: string | number | null | string[]) => {
    setTyped(field)
    setMeta({ [field]: next } as Partial<ItemMeta>)
  }
  const suggested = (field: MetaField) => showSuggested && !!suggestions?.fields[field] && !typed.has(field) && !fieldEmpty(meta[field])
  const acceptField = (field: MetaField) => {
    if (suggestions?.fields[field] !== undefined) {
      setTyped(field)
      setMeta({ [field]: suggestions.fields[field] } as Partial<ItemMeta>)
    }
  }
  const acceptAll = () => {
    if (!suggestions) return
    const patch: Partial<ItemMeta> = {}
    for (const [field, value] of Object.entries(suggestions.fields) as [MetaField, unknown][]) {
      if (value === undefined) continue
      setTyped(field)
      ;(patch as Record<string, unknown>)[field] = value
    }
    if (Object.keys(patch).length) setMeta(patch)
  }
  const suggestionChip = (field: MetaField) => suggested(field) ? <button type="button" className="mb-suggestion-chip" onClick={() => acceptField(field)}>{MB.edit.suggestedPrefix} {String(suggestions!.fields[field])} <span>{MB.edit.acceptSuggestion}</span></button> : null
  return <div className="mb-fields">
    <div className="mb-field-row">
      <TextField label={titleFor(kind)} name="title" value={value('title')} onChange={(v) => set('title', v)} required suggested={!!suggestions?.fields.title && !typed.has('title') && !showSuggested} />
      {suggestionChip('title')}
      {kind !== 'journal' && <TextField label={MB.fields.subtitle} name="subtitle" value={value('subtitle')} onChange={(v) => set('subtitle', v)} optional suggested={!!suggestions?.fields.subtitle && !typed.has('subtitle') && !showSuggested} />}
    </div>
    <div className="mb-field-row">
      <div className="fld">
        <label className="fld__label" htmlFor="mb-author-0">{MB.fields.authors}<span className="fld__opt"> ({MB.common.optional})</span>{suggestions?.fields.authors && !typed.has('authors') && !showSuggested ? <span className="sugg"><span aria-hidden>✦</span> Suggested</span> : null}</label>
        <div className="mb-authors">
          {(meta.authors.length ? meta.authors : ['']).map((author, index) => <div className="mb-inline-field" key={`${index}-${author}`}>
            <GlassInput id={`mb-author-${index}`} size="lg" value={author} onValueChange={(next) => { const nextAuthors = [...(meta.authors.length ? meta.authors : [''])]; nextAuthors[index] = next; set('authors', nextAuthors.filter(Boolean)) }} clearable className="w-full" />
            {meta.authors.length > 1 && <GlassButton size="sm" onClick={() => set('authors', meta.authors.filter((_, i) => i !== index))} aria-label={memberFill(MB.common.removeAuthor, { number: index + 1 })}>{MB.common.remove}</GlassButton>}
          </div>)}
          <GlassButton size="sm" onClick={() => set('authors', [...meta.authors, ''])}>{MB.common.addAuthor}</GlassButton>
        </div>
        {suggestionChip('authors')}
      </div>
      <TextField label={MB.fields.language} name="language" value={value('language')} onChange={(v) => set('language', v)} optional hint={MB.fields.languageHint} suggested={!!suggestions?.fields.language && !typed.has('language') && !showSuggested} />
    </div>
    {kind !== 'journal' ? <>
      <div className="mb-field-row mb-field-row--three"><TextField label={MB.fields.year} name="year" type="number" inputMode="numeric" value={value('year')} onChange={(v) => set('year', v ? Number(v) : null)} optional /><TextField label={MB.fields.publisher} name="publisher" value={value('publisher')} onChange={(v) => set('publisher', v)} optional /><TextField label={MB.fields.isbn} name="isbn" value={value('isbn')} onChange={(v) => set('isbn', v)} optional /></div>
      <TextField label={MB.fields.subjects} name="subjects" value={listText(meta.subjects)} onChange={(v) => set('subjects', commaList(v))} optional hint={MB.fields.subjectsHint} suggested={!!suggestions?.fields.subjects && !typed.has('subjects') && !showSuggested} />
      <TextArea label={MB.fields.description} name="description" value={value('description')} onChange={(v) => set('description', v)} optional rows={5} suggested={!!suggestions?.fields.description && !typed.has('description') && !showSuggested} />
    </> : <>
      <div className="mb-field-row"><TextField label={MB.fields.journalName} name="journalName" value={value('journalName')} onChange={(v) => set('journalName', v)} optional suggested={!!suggestions?.fields.journalName && !typed.has('journalName') && !showSuggested} /><TextField label={MB.fields.issn} name="issn" value={value('issn')} onChange={(v) => set('issn', v)} optional /></div>
      <div className="mb-field-row mb-field-row--four"><TextField label={MB.fields.year} name="year" type="number" inputMode="numeric" value={value('year')} onChange={(v) => set('year', v ? Number(v) : null)} optional /><TextField label={MB.fields.volume} name="volume" value={value('volume')} onChange={(v) => set('volume', v)} optional /><TextField label={MB.fields.issue} name="issue" value={value('issue')} onChange={(v) => set('issue', v)} optional /><TextField label={MB.fields.pages} name="pages" value={value('pages')} onChange={(v) => set('pages', v)} optional /></div>
      <TextField label={MB.fields.doi} name="doi" value={value('doi')} onChange={(v) => set('doi', v)} optional suggested={!!suggestions?.fields.doi && !typed.has('doi') && !showSuggested} />
      <TextArea label={MB.fields.abstract} name="abstract" value={value('abstract')} onChange={(v) => set('abstract', v)} optional rows={5} suggested={!!suggestions?.fields.abstract && !typed.has('abstract') && !showSuggested} />
      <TextField label={MB.fields.keywords} name="keywords" value={listText(meta.keywords)} onChange={(v) => set('keywords', commaList(v))} optional hint={MB.fields.keywordsHint} suggested={!!suggestions?.fields.keywords && !typed.has('keywords') && !showSuggested} />
    </>}
    {showSuggested && suggestions && <div className="mb-suggestion-list"><div className="mb-suggestion-heading"><span>{MB.edit.suggestionsTitle}</span><span className="mb-suggestion-source">{suggestions.source === 'local' ? MB.worker.localOnly : 'Suggested from the file'}</span><GlassButton size="sm" onClick={acceptAll}>{MB.common.acceptAll}</GlassButton></div><p>{MB.edit.suggestionsHint}</p>{Object.entries(suggestions.fields).filter(([field]) => typed.has(field as MetaField) || !fieldEmpty(meta[field as MetaField])).map(([field, suggestion]) => <button type="button" className="mb-suggestion-chip" key={field} onClick={() => acceptField(field as MetaField)}>{MB.edit.suggestedPrefix} {String(suggestion)} <span>{MB.edit.acceptSuggestion}</span></button>)}</div>}
  </div>
}

function VisibilityChoice({ visibility, onChange }: { visibility: Visibility; onChange: (value: Visibility) => void }) {
  return <fieldset className="mb-visibility"><legend>{MB.upload.visibility}</legend><label><input type="radio" name="visibility" checked={visibility === 'private'} onChange={() => onChange('private')} /> <span>{MB.upload.visibilityPrivate}</span></label><label><input type="radio" name="visibility" checked={visibility === 'public'} onChange={() => onChange('public')} /> <span>{MB.upload.visibilityPublic}</span></label></fieldset>
}

function KindChoice({ kind, ext, onChange }: { kind: Kind; ext?: string; onChange: (value: Kind) => void }) {
  const kinds = (['book', 'journal'] as const).filter((option) => !ext || FORMATS[option].includes(ext))
  if (kinds.length < 2 || (kind !== 'book' && kind !== 'journal')) return null
  return <div className="mb-kind-row"><span className="mb-kind-label" aria-hidden="true">{MB.upload.kindLabel}</span><GlassTabs aria-label={MB.upload.kindLabel} value={kind} onValueChange={onChange} options={kinds.map((option) => ({ value: option, label: MB.upload[option] }))} size="md" /></div>
}

function WorkerStatus({ item, online, compact = false, retry = false }: { item: Item; online: boolean; compact?: boolean; retry?: boolean }) {
  return <div className={`mb-worker ${compact ? 'mb-worker--compact' : ''}`} aria-live="polite"><Chip tone={workerTone(item.job.state)} dot>{workerLabel(item.job.state)}</Chip><span className="mb-worker-detail">{workerDetail(item, online)}{item.job.state === 'extracting' || item.job.state === 'enriching' ? ` ${item.job.progress}%` : ''}</span>{retry && item.job.state === 'failed' && <GlassButton size="sm" onClick={() => actions.retryJob(item.id)}>{MB.worker.retry}</GlassButton>}</div>
}

function UploadDrop({ kind, maxMiB, onFile, error }: { kind: Kind; maxMiB: number; onFile: (file: { name: string; size: number; raw?: File }) => void; error?: string | null }) {
  const input = useRef<HTMLInputElement>(null)
  const [note, setNote] = useState<string | null>(null)
  const choose = () => input.current?.click()
  const accept = FORMATS[kind].map((ext) => `.${ext}`).join(',')
  const take = (files: File[]) => {
    if (files.length > 1) { setNote(memberFill(MB.upload.oneAtATimeError, { n: files.length })); return }
    const file = files[0]
    if (!file) return
    setNote(null)
    onFile({ name: file.name, size: file.size, raw: file })
  }
  const dragging = useFileDrop(true, take)
  const formats = kind === 'book' ? MB.upload.dropHintBook : MB.upload.dropHintJournal
  const message = note ?? error
  return <>
    <div className={`mb-drop ${message ? 'mb-drop--error' : ''}`} data-active={dragging ? 'true' : undefined} role="group" aria-label={MB.profile.dropKeyboard}>
      <FileIcon className="mb-drop-icon" /><strong>{MB.profile.dropTitle}</strong><span className="mb-drop-hint">{formats}</span><span className="mb-drop-hint">{memberFill(MB.upload.sizeHint, { size: formatSize(maxMiB * MiB) })}</span><span className="mb-drop-one">{MB.upload.oneAtATime}</span><GlassButton size="md" onClick={choose}>{MB.profile.dropChoose}</GlassButton><input ref={input} className="visually-hidden" type="file" accept={accept} onChange={(event: ChangeEvent<HTMLInputElement>) => { take(Array.from(event.target.files ?? [])); event.target.value = '' }} aria-label={MB.upload.fileInputLabel} />{message && <p className="mb-upload-error" role="alert">{message}</p>}
    </div>
    {dragging && <div className="mb-drop-overlay" aria-hidden="true"><div className="mb-drop-overlay__frame"><FileIcon className="mb-drop-overlay__icon" /><strong>{kind === 'book' ? MB.upload.dropOverlayBook : MB.upload.dropOverlayJournal}</strong><span>{formats}</span><span>{MB.upload.oneAtATime}</span></div></div>}
  </>
}

function UploadSamples({ onPick }: { onPick: (file: { name: string; size: number }, kind?: Kind) => void }) {
  if (import.meta.env.MODE === 'live') return null
  const samples: { name: string; size: number; label: string; kind?: Kind }[] = [
    { name: 'sample-book.epub', size: 2.1 * MiB, label: MB.upload.sampleBook, kind: 'book' },
    { name: 'sample-journal-article.pdf', size: 0.8 * MiB, label: MB.upload.sampleJournal, kind: 'journal' },
    { name: 'sample-notes.pdf', size: 0.7 * MiB, label: MB.upload.sampleNotes, kind: 'book' },
    { name: 'sample-scan.pdf', size: 1.4 * MiB, label: MB.upload.sampleScan, kind: 'book' },
    { name: 'too-big.pdf', size: 2 * 1024 * MiB, label: MB.upload.sampleBig, kind: 'book' },
    { name: 'setup.exe', size: 0.2 * MiB, label: MB.upload.sampleExe, kind: 'book' },
    { name: 'fail-upload.pdf', size: 0.5 * MiB, label: MB.upload.sampleNetwork, kind: 'book' },
  ]
  return <div className="mb-samples"><p className="mb-section-label">{MB.upload.prototypeTitle}</p><p className="mb-fine">{MB.upload.prototypeHint}</p><div className="mb-sample-grid">{samples.map((sample) => <GlassButton key={sample.name} size="sm" onClick={() => onPick({ name: sample.name, size: sample.size }, sample.kind)}>{sample.label}</GlassButton>)}</div></div>
}

export function ProfileHome() {
  const viewer = useStore(viewerOf)
  const items = useStore((s) => s.items)
  const settings = useStore((s) => s.settings)
  const worker = useStore((s) => s.worker)
  const route = useRoute()
  const [filter, setFilter] = useState<'all' | Visibility | 'trash'>('all')
  const [passwordOpen, setPasswordOpen] = useState(false)
  const mine = useMemo(() => items.filter((item) => item.deletedAt === null && item.ownerId === viewer?.id), [items, viewer?.id])
  const trash = useMemo(() => items.filter((item) => item.deletedAt !== null && item.ownerId === viewer?.id), [items, viewer?.id])
  const inTrash = filter === 'trash'
  const source = inTrash ? trash : mine
  const shown = useMemo(() => source.filter((item) => inTrash || filter === 'all' || item.visibility === filter), [source, filter, inTrash])
  const finder = useItemFinder(shown, { resetKey: filter })
  const { paged } = finder
  const selection = useSelection(finder.results)
  useEffect(() => { if (route.query.get('focus') === 'uploads') document.getElementById('uploads')?.scrollIntoView({ block: 'start' }) }, [route.query])
  if (!viewer) return null
  return <div className="mb-page"><PageHead label={MB.profile.eyebrow} title={<>{memberFill(MB.profile.greeting, { greeting: greeting(), name: viewer.displayName })} <Avatar name={viewer.displayName} size={44} /></>} lead={MB.profile.addQuestion} />
    <Panel title={MB.profile.addHeading} className="mb-add-panel"><div className="mb-upload-actions"><GlassActionButton material="tinted" className="mb-primary-action" onAction={() => { navigate('/me/upload?kind=book'); return Promise.resolve() }}>{MB.profile.uploadBook}</GlassActionButton><GlassActionButton material="tinted" className="mb-primary-action" onAction={() => { navigate('/me/upload?kind=journal'); return Promise.resolve() }}>{MB.profile.uploadJournal}</GlassActionButton></div><UploadDrop kind="book" maxMiB={settings.maxFileMiB} onFile={(file) => { handoff = { file }; navigate('/me/upload?kind=book') }} /></Panel>
    <Panel id="uploads" title={MB.profile.myUploads} actions={<GlassTabs aria-label={MB.profile.uploadFilter} value={filter} onValueChange={(next) => { setFilter(next); selection.clear() }} options={[{ value: 'all', label: MB.profile.all }, { value: 'public', label: MB.profile.public }, { value: 'private', label: MB.profile.private }, { value: 'trash', label: FILES.trashTab }]} size="sm" />} className="mb-uploads-panel">
      {source.length > 0 && <ItemFinder finder={finder} label="Search my uploads" />}
      {inTrash && <p className="file-note">{FILES.trashNote(settings.softDeleteDays)}</p>}
      {paged.total ? <div data-paged=""><SelectionBar page={paged.items} selection={selection} trashed={inTrash} /><div className="mb-item-list">{paged.items.map((item) => <UploadCard key={item.id} item={item} online={worker.online} selection={selection} />)}</div><ListPager page={paged.page} pages={paged.pages} step={paged.step} label="Upload pages" className="paged__foot" /></div> : <Empty icon={<TrayIcon className="size-6" />} title={shown.length ? 'No uploads match' : inTrash ? FILES.trashEmpty : MB.profile.emptyTitle}>{shown.length ? 'Try fewer words or clear the filters.' : inTrash ? undefined : MB.profile.emptyText}</Empty>}
    </Panel>
    <Panel title={MB.profile.accountTitle} className="mb-account-panel"><div className="mb-account-head"><Avatar name={viewer.displayName} size={44} /><div><strong>{viewer.displayName}</strong><p>{MB.profile.usernamePrefix}{viewer.username}</p><p className="mb-account-email">{viewer.email}</p></div></div><Facts rows={[[MB.profile.memberSince, dayStamp(viewer.createdAt)], [MB.profile.storageLabel, memberFill(MB.profile.storageUsed, { used: formatSize(usedBytes({ users: [viewer], items, viewerId: viewer.id } as never, viewer.id)), quota: `${settings.quotaGiB}\u00a0GB` })]]} /><div className="mb-account-controls"><Switch checked={viewer.showOnPublic} onChange={(checked) => actions.updateProfile({ showOnPublic: checked })} label={MB.profile.publicName} description={MB.profile.publicNameHint} color="#0a6cff" /><div className="mb-account-actions"><GlassButton onClick={() => setPasswordOpen(true)}>{MB.profile.changePassword}</GlassButton><GlassButton onClick={() => { actions.signOut(); navigate('/'); toast(MB.toast.signedOut) }}>{MB.profile.signOut}</GlassButton></div></div></Panel>
    <PasswordDialog open={passwordOpen} onOpenChange={setPasswordOpen} />
  </div>
}

function UploadCard({ item, online, selection }: { item: Item; online: boolean; selection: Selection }) {
  const [visibility, setVisibility] = useState(item.visibility)
  const files = useFileActions(item)
  const trashed = item.deletedAt !== null
  useEffect(() => setVisibility(item.visibility), [item.visibility])
  const changeVisibility = async (next: Visibility) => {
    const previous = visibility
    setVisibility(next)
    try { await actions.setVisibility(item.id, next); toast.success(next === 'public' ? MB.toast.nowPublic : MB.toast.nowPrivate) } catch { setVisibility(previous); toast.error(MB.toast.visibilityFailed) }
  }
  return <article className="mb-item-card" data-selected={selection.has(item.id) || undefined} {...files.rowProps}><div className="mb-item-lead"><SelectBox item={item} selection={selection} /><Monogram title={item.meta.title} hue={item.coverHue} size={58} /></div><div className="mb-item-main"><div className="mb-item-title-line"><h3>{item.meta.title}</h3><Chip>{KIND_LABEL[item.kind] ?? item.kind}</Chip>{item.meta.year && <Chip>{item.meta.year}</Chip>}</div><p className="mb-item-byline">{item.meta.authors.join(', ') || MB.profile.noAuthors}</p>{trashed ? <p className="mb-item-byline">{FILES.labels.deleted} <Stamp at={item.deletedAt} />{item.purgeAfter ? <> · {FILES.purgesOn} <Stamp at={item.purgeAfter} /></> : null}{files.locked ? ` · ${FILES.removedByAdmin}` : ''}</p> : <WorkerStatus item={item} online={online} compact />}</div><div className="mb-item-tools">{!trashed && <><span className="mb-vis-text" data-public={visibility === 'public' || undefined} aria-hidden>{visibilityText(visibility)}</span><Switch checked={visibility === 'public'} onChange={(next) => void changeVisibility(next ? 'public' : 'private')} label={memberFill(MB.profile.visibilityLabel, { title: item.meta.title, visibility: nextVisibility(visibility) })} color="#0a6cff" size="sm" /></>}{files.menu(<GlassDropdownMenuTrigger className="mb-more" aria-label={MB.common.more}>•••</GlassDropdownMenuTrigger>)}</div>{files.dialogs}</article>
}

function nextVisibility(value: Visibility) { return value === 'public' ? MB.common.private.toLowerCase() : MB.common.public.toLowerCase() }

export function UploadPage() {
  const route = useRoute()
  const settings = useStore((s) => s.settings)
  const worker = useStore((s) => s.worker)
  const [kind, setKind] = useState<Kind>((route.query.get('kind') as Kind) === 'journal' ? 'journal' : handoff?.kind ?? 'book')
  const [file, setFile] = useState<{ name: string; size: number; raw?: File } | null>(handoff?.file ?? null)
  const [error, setError] = useState<string | null>(null)
  const [progress, setProgress] = useState(0)
  const [item, setItem] = useState<Item | null>(null)
  const [meta, setMeta] = useState<ItemMeta>({ ...emptyMeta() })
  const [typed, setTypedState] = useState<Set<MetaField>>(new Set())
  const [visibility, setVisibility] = useState<Visibility>('private')
  const [saving, setSaving] = useState(false)
  const [discardOpen, setDiscardOpen] = useState(false)
  const items = useStore((s) => s.items)
  useEffect(() => { if (item) { const latest = items.find((candidate) => candidate.id === item.id); if (latest) { setItem(latest); setMeta((current) => mergeSuggestions(current, latest, typed)) } } }, [items, item?.id, typed])
  useEffect(() => { const chosen = handoff; handoff = null; if (chosen?.file) void acceptFile(chosen.file, chosen.kind) }, [])
  const setTyped = (field: MetaField) => setTypedState((current) => new Set(current).add(field))
  const acceptFile = async (chosen: { name: string; size: number; raw?: File }, chosenKind = kind) => {
    setFile(chosen); setError(null); setProgress(0)
    const result = await actions.upload({ kind: chosenKind, file: chosen }, setProgress)
    if (!result.ok) { setError(uploadError(result.error, settings.maxFileMiB)); return }
    setItem(result.item); setMeta(result.item.meta)
  }
  const save = async () => {
    if (!item) { if (!file) { setError(MB.upload.noFile); return }; await acceptFile(file, kind); return }
    if (!meta.title.trim()) { setError(MB.upload.titleRequired); return }
    setSaving(true); await actions.updateItem(item.id, meta, kind); if (visibility !== item.visibility) await actions.setVisibility(item.id, visibility); setSaving(false); toast.success(visibility === 'public' ? MB.toast.published : MB.toast.saved); navigate('/me')
  }
  const discard = async () => { if (item) await actions.deleteItem(item.id); setDiscardOpen(false); toast(MB.toast.discarded); navigate('/me') }
  return <div className="mb-page"><PageHead label={MB.upload.eyebrow} title={kind === 'book' ? MB.upload.titleBook : MB.upload.titleJournal} lead={MB.upload.lead} /><Panel title={<span className="mb-panel-title"><span className="mb-step">{item ? '02' : '01'}</span>{item ? MB.upload.detailsStep : MB.upload.fileStep}</span>} className="mb-upload-panel"><KindChoice kind={kind} ext={item?.file.ext} onChange={setKind} />{!item && <><UploadDrop kind={kind} maxMiB={settings.maxFileMiB} onFile={(chosen) => void acceptFile(chosen, kind)} error={error} /><FilePill file={file} onRemove={() => { setFile(null); setProgress(0); setError(null) }} />{file && progress > 0 && progress < 100 && <Progress value={progress} label={MB.upload.progressLabel} />}{error && !file && <p className="mb-upload-error" role="alert">{error}</p>}<UploadSamples onPick={(chosen, sampleKind) => { const nextKind = sampleKind ?? kind; setKind(nextKind); void acceptFile(chosen, nextKind) }} /></>}{item && <><div className="mb-detail-layout"><div className="mb-cover-preview"><Monogram title={meta.title} hue={item.coverHue} size={126} />{file && <p className="mb-cover-file"><strong>{file.name}</strong><span>{formatSize(file.size)}</span></p>}</div><FieldEditor kind={kind} meta={meta} setMeta={(patch) => setMeta((current) => ({ ...current, ...patch }))} typed={typed} setTyped={setTyped} suggestions={item.suggestion ?? undefined} /></div><WorkerStatus item={item} online={worker.online} /><VisibilityChoice visibility={visibility} onChange={setVisibility} /><div className="form-acts"><GlassButton onClick={() => setDiscardOpen(true)}>{MB.upload.cancel}</GlassButton><span className="mb-form-spacer" /><GlassActionButton onAction={save} pendingLabel={MB.upload.saving} disabled={saving}>{visibility === 'public' ? MB.upload.savePublic : MB.upload.savePrivate}</GlassActionButton></div><GlassDialog alert open={discardOpen} onOpenChange={setDiscardOpen}><GlassDialogContent><GlassDialogTitle>{MB.upload.discard}</GlassDialogTitle><GlassDialogDescription>{MB.upload.discardText}</GlassDialogDescription><GlassDialogFooter><GlassDialogClose>{MB.common.cancel}</GlassDialogClose><GlassDialogClose variant="solid" onClick={() => void discard()}>{MB.upload.discardConfirm}</GlassDialogClose></GlassDialogFooter></GlassDialogContent></GlassDialog></>}</Panel></div>
}

function FilePill({ file, onRemove }: { file: { name: string; size: number } | null; onRemove: () => void }) { return file ? <div className="mb-file-pill"><FileIcon /><span><strong>{file.name}</strong><small>{formatSize(file.size)}</small></span><GlassButton size="sm" onClick={onRemove}>{MB.common.remove}</GlassButton></div> : null }
function Progress({ value, label }: { value: number; label: string }) { return <div className="mb-progress-wrap"><div className="mb-progress-meta"><span>{label}</span><span>{value}%</span></div><div className="meter" role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={value} style={{ '--p': value / 100 } as React.CSSProperties}><span className="meter__fill" /></div></div> }
function emptyMeta(): ItemMeta { return { title: '', subtitle: '', authors: [], language: '', year: null, publisher: '', isbn: '', journalName: '', issn: '', volume: '', issue: '', pages: '', doi: '', abstract: '', keywords: [], subjects: [], description: '' } }
function mergeSuggestions(current: ItemMeta, item: Item, typed: Set<MetaField>) { if (!item.suggestion) return current; const next = { ...current }; for (const [field, value] of Object.entries(item.suggestion.fields) as [MetaField, unknown][]) if (!typed.has(field) && fieldEmpty(next[field])) (next as Record<string, unknown>)[field] = value; return next }
function uploadError(error: UploadError, maxMiB: number) { return error === 'too_large' ? memberFill(MB.validation.tooLarge, { size: formatSize(maxMiB * MiB) }) : error === 'bad_type' ? MB.validation.badType : error === 'quota' ? MB.validation.quota : error === 'duplicate' ? MB.validation.duplicate : MB.validation.network }

export function ItemEditPage({ id }: { id: string }) {
  const state = useStore((s) => s)
  const viewer = viewerOf(state)
  const item = state.items.find((candidate) => candidate.id === id)
  if (!item || !viewer || (item.ownerId !== viewer.id && viewer.role !== 'admin') || item.deletedAt) return <NotFoundFallback />
  return <ItemEditor item={item} />
}

function ItemEditor({ item }: { item: Item }) {
  const items = useStore((s) => s.items)
  const worker = useStore((s) => s.worker)
  const [kind, setKind] = useState(item.kind)
  const [meta, setMeta] = useState(item.meta)
  const [typed, setTypedState] = useState<Set<MetaField>>(new Set())
  const [visibility, setVisibility] = useState(item.visibility)
  const setTyped = (field: MetaField) => setTypedState((current) => new Set(current).add(field))
  const latest = items.find((candidate) => candidate.id === item.id) ?? item
  useEffect(() => { setMeta((current) => mergeSuggestions(current, latest, typed)) }, [latest, typed])
  const save = () => { actions.updateItem(item.id, meta, kind); if (visibility !== latest.visibility) void actions.setVisibility(item.id, visibility); toast.success(MB.edit.saved); navigate(`/item/${item.id}`) }
  const deleteItem = async () => { await trashItems([item]); navigate('/me') }
  return <div className="mb-page"><PageHead label={kind === 'journal' ? MB.edit.eyebrowJournal : MB.edit.eyebrowBook} title={MB.edit.title} lead={MB.edit.lead} /><Panel title={item.meta.title} className="mb-editor-panel"><KindChoice kind={kind} ext={item.file.ext} onChange={setKind} /><div className="mb-detail-layout"><div className="mb-cover-preview"><Monogram title={meta.title} hue={item.coverHue} size={126} /></div><FieldEditor kind={kind} meta={meta} setMeta={(patch) => setMeta((current) => ({ ...current, ...patch }))} typed={typed} setTyped={setTyped} suggestions={latest.suggestion ?? undefined} showSuggested /></div><WorkerStatus item={latest} online={worker.online} retry /><VisibilityChoice visibility={visibility} onChange={setVisibility} /><div className="mb-editor-actions"><GlassButton onClick={() => navigate('/me')}>{MB.common.cancel}</GlassButton><GlassButton onClick={() => downloadItems([item])}>{MB.edit.download}</GlassButton><GlassButton onClick={() => void deleteItem()}>{FILES.trash}</GlassButton><GlassActionButton onAction={() => { save(); return Promise.resolve() }}>{MB.common.save}</GlassActionButton></div></Panel></div>
}

export function ItemPage({ id }: { id: string }) {
  const state = useStore((s) => s)
  const item = state.items.find((candidate) => candidate.id === id)
  if (!canSee(state, item)) return <NotFoundFallback />
  return <ItemView item={item} />
}

function ItemView({ item }: { item: Item }) {
  const state = useStore((s) => s)
  const viewer = viewerOf(state)
  const files = useFileActions(item, { onTrashed: () => navigate('/me') })
  const owner = state.users.find((user) => user.id === item.ownerId)
  const isPrivateOwner = item.visibility === 'private' && !!viewer && (viewer.id === item.ownerId || viewer.role === 'admin')
  const kindLabel = KIND_LABEL[item.kind] ?? item.kind
  const title = item.kind === 'journal' ? MB.common.aboutJournal : `About this ${kindLabel.toLowerCase()}`
  const desc = item.kind === 'journal' ? item.meta.abstract : item.meta.description
  const copyChecksum = () => void copyWithToast(item.file.sha256, FILES.checksumCopied)
  return <div className="mb-page"><PageHead label={`${kindLabel} · ${item.visibility === 'public' ? MB.common.public : MB.common.private}`} title={item.meta.title} lead={<>{item.meta.authors.join(', ') || MB.item.member} · {item.meta.year ?? MB.profile.noYear} · {item.meta.language || MB.profile.noLanguage}</>} />{isPrivateOwner && <Notice tone="warn" title={MB.item.privateBanner} />}
    <Panel className="mb-item-page-panel"><div className="mb-item-hero" {...files.rowProps}><Monogram title={item.meta.title} hue={item.coverHue} size={150} /><div className="mb-item-summary"><Facts rows={[[MB.common.format, item.file.ext.toUpperCase()], [MB.common.size, formatSize(item.file.size)], [MB.common.pages, item.file.pages ?? '—'], [MB.common.uploaded, <Stamp at={item.createdAt} />], [MB.common.sharedBy, owner?.showOnPublic || isPrivateOwner ? <A to={`/u/${owner?.username}`}>{owner?.displayName}</A> : MB.item.member]]} /><div className="mb-item-actions"><GlassButton asChild material="tinted" className="mb-primary-action" icon={<DownloadIcon />} iconPosition="start"><a href={`/api/v2/items/${item.id}/download`}>{MB.item.readDownload}</a></GlassButton>{isPrivateOwner && <><Switch checked={item.visibility === 'public'} onChange={(next) => void (async () => { try { await actions.setVisibility(item.id, next ? 'public' : 'private'); toast.success(next ? MB.toast.nowPublic : MB.toast.nowPrivate) } catch { toast.error(MB.toast.visibilityFailed) } })()} label={memberFill(MB.profile.visibilityLabel, { title: item.meta.title, visibility: item.visibility === 'public' ? MB.common.private.toLowerCase() : MB.common.public.toLowerCase() })} /><GlassButton onClick={() => navigate(`/me/items/${item.id}`)}>{MB.item.edit}</GlassButton></>}{files.menu(<GlassDropdownMenuTrigger aria-label={MB.common.more}>{MB.common.more}</GlassDropdownMenuTrigger>)}</div><div className="mb-checksum"><span>{MB.common.checksum} <code>{item.file.sha256.slice(0, 16)}…</code></span><GlassButton size="sm" onClick={copyChecksum} aria-label={MB.common.copy}><CopyIcon />{MB.common.copy}</GlassButton></div></div></div>{files.dialogs}</Panel>
    <Panel title={title} className="mb-about-panel"><p>{desc || (item.kind === 'journal' ? MB.item.noAbstract : MB.item.noDescription)}</p>{item.kind === 'journal' && <Facts rows={[[MB.common.journalName, item.meta.journalName || '—'], [MB.common.volume, item.meta.volume || '—'], [MB.common.issue, item.meta.issue || '—'], [MB.common.pageRange, item.meta.pages || '—'], [MB.common.doi, item.meta.doi ? <a href={`https://doi.org/${item.meta.doi}`} target="_blank" rel="noopener noreferrer">{item.meta.doi} <ExternalIcon /></a> : '—']]} />}{(item.meta.subjects.length || item.meta.keywords.length) ? <div className="mb-tags"><strong>{item.kind === 'journal' ? MB.common.keywords : MB.common.subjects}</strong>{[...item.meta.subjects, ...item.meta.keywords].map((tag) => <Chip key={tag}>{tag}</Chip>)}</div> : null}</Panel>
  </div>
}

export function PublicShelf({ handle }: { handle: string }) {
  const state = useStore((s) => s)
  const user = state.users.find((candidate) => candidate.username.toLowerCase() === handle.toLowerCase())
  const items = user ? state.items.filter((item) => item.ownerId === user.id && item.visibility === 'public' && item.deletedAt === null) : []
  const shelf = usePaged(items, handle)
  if (!user || user.status === 'suspended' || !user.showOnPublic) return <NotFoundFallback />
  return <div className="mb-page"><PageHead label={MB.shelf.eyebrow} title={<>{user.displayName} <Avatar name={user.displayName} size={44} /></>} lead={`${MB.profile.memberSince} ${monthStamp(user.createdAt)}`} /><Panel title={MB.shelf.itemsTitle} className="mb-shelf-panel">{items.length ? <div data-paged=""><div className="mb-shelf-grid">{shelf.items.map((item) => <A className="mb-shelf-card" key={item.id} to={`/item/${item.id}`}><Monogram title={item.meta.title} hue={item.coverHue} size={78} /><div><h3>{item.meta.title}</h3><p>{item.meta.authors.join(', ') || MB.item.member}</p><div><Chip>{KIND_LABEL[item.kind] ?? item.kind}</Chip>{item.meta.year && <Chip>{item.meta.year}</Chip>}</div></div></A>)}</div><ListPager page={shelf.page} pages={shelf.pages} step={shelf.step} label="Shelf pages" className="paged__foot" /></div> : <Empty title={MB.shelf.emptyTitle}>{MB.shelf.emptyText}</Empty>}</Panel></div>
}

function PasswordDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const [current, setCurrent] = useState(''); const [next, setNext] = useState(''); const [confirm, setConfirm] = useState(''); const [error, setError] = useState('')
  const save = async () => { if (!current) return setError(MB.account.currentRequired); if (!next) return setError(MB.account.newRequired); if (next !== confirm) return setError(MB.account.mismatch); if (next.length < 12) return setError(MB.account.weak); const result = await actions.changePassword(current, next); if (result.ok) { onOpenChange(false); toast.success(MB.account.passwordChanged) } else setError(result.error === 'weak_password' ? MB.account.weak : MB.account.mismatch) }
  return <GlassDialog open={open} onOpenChange={onOpenChange}><GlassDialogContent><GlassDialogTitle>{MB.account.changePasswordTitle}</GlassDialogTitle><GlassDialogDescription>{MB.account.changePasswordText}</GlassDialogDescription><div className="mb-dialog-form"><TextField label={MB.account.currentPassword} name="current-password" type="password" value={current} onChange={setCurrent} autoComplete="current-password" error={error || null} /><TextField label={MB.account.newPassword} name="new-password" type="password" value={next} onChange={setNext} autoComplete="new-password" /><TextField label={MB.account.confirmPassword} name="confirm-password" type="password" value={confirm} onChange={setConfirm} autoComplete="new-password" /></div><GlassDialogFooter><GlassDialogClose>{MB.common.cancel}</GlassDialogClose><GlassDialogClose variant="solid" onClick={() => void save()}>{MB.account.savePassword}</GlassDialogClose></GlassDialogFooter></GlassDialogContent></GlassDialog>
}

const NotFoundFallback = NotFound
