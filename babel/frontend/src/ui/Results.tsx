import { forwardRef, useMemo, useState, type ReactNode } from 'react'
import { GlassButton, GlassButtonGroup, GlassButtonGroupItem, GlassButtonGroupText } from '@/components/liquid-glass'
import { T, fill, pad } from '@/library/copy'
import type { Action, LibraryRecord, Source, SpellSuggestion } from '@/library/types'
import type { ActState, Library } from '@/library/useLibrary'
import { usePaged } from '@/library/paging'
import { ListPager } from './ListPager'
import { AlertIcon, ArrowLeftIcon, ArrowRightIcon, BooksIcon, CheckIcon, CloseIcon, CopyIcon, DashIcon, DownloadIcon, ExternalIcon, GlobeIcon, OfflineIcon, RefreshIcon, SearchEmptyIcon, SearchIcon } from './icons'

export const INK = 'bg-[#1d1d1f] text-white dark:bg-[#f5f5f7] dark:text-[#1d1d1f]'
export const SOFT = 'bg-black/[0.06] text-[#1d1d1f] dark:bg-white/10 dark:text-white'
export const GHOST = 'bg-white/60 text-[#1d1d1f] dark:bg-white/[0.04] dark:text-white'
const TONE: Record<Action['variant'], string> = { primary: INK, secondary: SOFT, ghost: GHOST }

type Props = {
  lib: Library
  demo: boolean
  onTry: (q: string) => void
  onQueue: (rec: LibraryRecord, a: Action) => void
  onLocal: () => void
  uploadedSlot?: ReactNode
  indexHeading?: boolean
  uploadedCount?: number
  othersShown?: boolean
  liveSlot?: ReactNode
  onRefresh?: () => void
  refreshing?: boolean
  refreshVisible?: boolean
  onSuggest?: (s: SpellSuggestion) => void
}

export const Results = forwardRef<HTMLElement, Props>(function Results({ lib, demo, onTry, onQueue, onLocal, uploadedSlot, uploadedCount = 0, othersShown = false, liveSlot, indexHeading = false, onRefresh, refreshing = false, refreshVisible = false, onSuggest }, ref) {
  const { view, src } = lib
  const remote = usePaged(view.remote ? view.items : [], view.shownKey ?? '')
  const items = view.remote ? remote.items : view.items
  const from = view.remote ? remote.from : (view.page - 1) * view.pageSize
  const width = from + items.length > 99 ? 3 : 2
  const paged = view.phase === 'results' && !view.remote && (view.page > 1 || view.hasMore)
  const words = useMemo(() => wordsOf(view.shown ? [view.shown.q, view.shown.title, view.shown.author].join(' ') : ''), [view.shown])

  let count = '[ -- ]'
  if (view.phase === 'searching') count = '[ ·· ]'
  else if (view.phase === 'error') count = '[ × ]'
  else if (view.phase === 'none') count = '[ 0 ]'
  else if (view.phase === 'results') count = `[ ${pad(from + 1, width)}–${pad(from + items.length, width)}${view.remote ? ' · ' + T.remoteRecord.toUpperCase() : ''} ]`

  const range = view.phase === 'results' ? count : null
  const headCount = indexHeading ? null : count
  const pager = paged ? (
    <Pager label={fill(T.page, { p: view.page })} ariaLabel={T.indexPagesA11y} canPrev={view.page > 1} canNext={view.hasMore} busy={view.paging} onPrev={() => lib.goPage(-1)} onNext={() => lib.goPage(1)} />
  ) : null
  const showRefresh = !!onRefresh && (refreshVisible || view.phase === 'results' || view.phase === 'none' || view.phase === 'error')

  return (
    <section ref={ref} id="lib-results" className="panel col" data-box="B7" aria-labelledby="lib-res-title" tabIndex={-1} data-phase={view.phase}>
      <header className="panel__head">
        <h2 id="lib-res-title" className="panel__title">
          <span className="idx">03</span>
          {T.results}
        </h2>
        {headCount && <span className="count">{headCount}</span>}
        {showRefresh && (
          <span className="panel__head-act">
            <GlassButton size="md" material="tinted" className={SOFT} icon={<RefreshIcon />} iconPosition="start" onClick={onRefresh} disabled={refreshing || view.phase === 'searching'} aria-label={T.refreshAllA11y}>
              {refreshing ? T.refreshingAll : T.refreshAll}
            </GlassButton>
          </span>
        )}
      </header>

      {lib.suggestion && onSuggest && view.phase === 'results' && <DidYouMean s={lib.suggestion} onSuggest={onSuggest} />}

      {uploadedSlot}
      {liveSlot}
      <div id="sec-index" className="sec-index" data-paged="">
      {view.phase === 'initial' && <Initial src={src} onTry={onTry} />}
      {view.phase === 'searching' && <Searching remote={lib.remote} />}
      {view.phase === 'error' && <Fail kind={view.fail ?? 'search'} onRetry={lib.submit} onLocal={onLocal} />}
      {view.phase === 'none' && (
        <NoMatches lib={lib} compact={othersShown || uploadedCount > 0} onTry={onTry} onLocal={onLocal} onSuggest={onSuggest} />
      )}
      {view.phase === 'results' && indexHeading && (
        <header className="grp-head grp-head--index">
          <span className="grp-head__orb" aria-hidden>
            <BooksIcon />
          </span>
          <div>
            <h3 className="grp-head__title">{T.indexHeading}{range && <span className="count grp-head__count">{range}</span>}</h3>
            <p className="grp-head__meta">{fill(items.length === 1 ? T.indexMetaOne : T.indexMeta, { n: items.length, src: src.label })}</p>
          </div>
        </header>
      )}
      {view.phase === 'results' && (
        <ol className="recs" data-paging={view.paging ? 'true' : 'false'} aria-busy={view.paging}>
          {items.map((rec, i) => (
            <RecordCard key={rec.key} rec={rec} n={from + i + 1} width={width} words={words} acts={lib.acts} demo={demo} onQueue={onQueue} />
          ))}
        </ol>
      )}
      {pager && <footer className="panel__foot">{pager}</footer>}
      {view.phase === 'results' && view.remote && <ListPager page={remote.page} pages={remote.pages} step={remote.step} label={T.indexPagesA11y} />}
      </div>
    </section>
  )
})

export function wordsOf(q: string) {
  return q
    .toLowerCase()
    .split(/\s+/)
    .filter((w) => w && !/^checksum-\d+$/.test(w))
    .map((w) => w.replace(/\*$/, ''))
    .filter(Boolean)
}

export function Hit({ text, words }: { text: string; words: string[] }) {
  const lower = text.toLowerCase()
  if (!words.length || lower.length !== text.length) return <>{text}</>
  const marks: [number, number][] = []
  for (const w of words) {
    let i = 0
    while ((i = lower.indexOf(w, i)) !== -1) {
      marks.push([i, i + w.length])
      i += w.length
    }
  }
  if (!marks.length) return <>{text}</>
  marks.sort((a, b) => a[0] - b[0] || b[1] - a[1])
  const merged: [number, number][] = []
  for (const m of marks) {
    const last = merged[merged.length - 1]
    if (last && m[0] <= last[1]) last[1] = Math.max(last[1], m[1])
    else merged.push([m[0], m[1]])
  }
  const out: ReactNode[] = []
  let at = 0
  merged.forEach(([a, b], k) => {
    if (a > at) out.push(text.slice(at, a))
    out.push(
      <mark key={k} className="hit">
        {text.slice(a, b)}
      </mark>,
    )
    at = b
  })
  if (at < text.length) out.push(text.slice(at))
  return <>{out}</>
}

function TryRow({ examples, onTry }: { examples: readonly string[]; onTry: (q: string) => void }) {
  return (
    <div className="try" data-box="B6">
      <span className="try__label">{T.tryLabel}</span>
      {examples.map((q) => (
        <GlassButton key={q} size="sm" material="tinted" className={`${SOFT} try__chip`} onClick={() => onTry(q)}>
          {q}
        </GlassButton>
      ))}
    </div>
  )
}

function DidYouMean({ s, onSuggest }: { s: SpellSuggestion; onSuggest: (s: SpellSuggestion) => void }) {
  return (
    <p className="didyou" role="status">
      <SearchIcon className="didyou__icon" aria-hidden />
      <span className="didyou__label">{T.didYouMean}</span>
      <GlassButton size="sm" material="tinted" className={`${SOFT} didyou__btn`} onClick={() => onSuggest(s)} aria-label={fill(T.didYouMeanA11y, { text: s.text })}>
        {s.text}
      </GlassButton>
    </p>
  )
}

function NoMatches({ lib, compact, onTry, onLocal, onSuggest }: { lib: Library; compact: boolean; onTry: (q: string) => void; onLocal: () => void; onSuggest?: (s: SpellSuggestion) => void }) {
  const { src, view } = lib
  const suggestion = onSuggest ? lib.suggestion : null
  const shown = view.shown
  const q = (shown?.q || [shown?.title, shown?.author].filter(Boolean).join(' ') || '').trim()
  const shownQ = q.length > 60 ? q.slice(0, 57) + '…' : q
  const last = (shown?.q ?? '').trim().split(/\s+/).pop() ?? ''
  const prefix = shown?.q && src.kind !== 'remote' && /^[\p{L}\p{N}]{3,}$/u.test(last) ? shown.q.trim() + '*' : null
  const allLocal = src.code !== 'D0'
  const actions = (
    <div className="nomatch__acts">
      {suggestion && onSuggest && (
        <GlassButton size={compact ? 'sm' : 'md'} material="tinted" className={INK} icon={<SearchIcon />} iconPosition="start" onClick={() => onSuggest(suggestion)} aria-label={fill(T.didYouMeanA11y, { text: suggestion.text })}>
          {compact ? `${T.didYouMean} “${suggestion.text}”?` : fill(T.noneSuggest, { text: suggestion.text })}
        </GlassButton>
      )}
      {prefix && (
        <GlassButton size={compact ? 'sm' : 'md'} material="tinted" className={SOFT} icon={<SearchIcon />} iconPosition="start" onClick={() => onTry(prefix)}>
          {fill(T.nonePrefix, { q: prefix })}
        </GlassButton>
      )}
      {allLocal && (
        <GlassButton size={compact ? 'sm' : 'md'} material="tinted" className={SOFT} icon={<BooksIcon />} iconPosition="start" onClick={onLocal}>
          {T.useLocal}
        </GlassButton>
      )}
      {!compact && (
        <GlassButton size="md" material="tinted" className={SOFT} icon={<CloseIcon />} iconPosition="start" onClick={lib.clearAll}>
          {T.clearSearch}
        </GlassButton>
      )}
    </div>
  )
  if (compact) {
    return (
      <div className="nomatch nomatch--compact" data-box="B7b" role="status">
        <header className="grp-head grp-head--index">
          <span className="grp-head__orb" aria-hidden><SearchEmptyIcon /></span>
          <div>
            <h3 className="grp-head__title">{T.indexHeading}</h3>
            <p className="grp-head__meta">{shownQ ? fill(T.noneCompact, { q: shownQ, src: src.label }) : fill(T.noneCompactBare, { src: src.label })}</p>
          </div>
        </header>
        {(suggestion || prefix || allLocal) && actions}
      </div>
    )
  }
  return (
    <div className="nomatch" data-box="B7b" role="status">
      <span className="nomatch__tile" aria-hidden><SearchEmptyIcon className="size-7" /></span>
      <p className="nomatch__code">{src.label === src.code ? src.code : `${src.code} · ${src.label}`}</p>
      <h3 className="nomatch__title">{shownQ ? fill(T.noneTitleQ, { q: shownQ }) : fill(T.noneTitle, { src: src.label })}</h3>
      <p className="nomatch__text">{suggestion ? <>{T.didYouMean} <strong>{suggestion.text}</strong>?</> : T.noneText}</p>
      {actions}
      {src.examples.length > 0 && <TryRow examples={src.examples} onTry={onTry} />}
    </div>
  )
}

function Initial({ src, onTry }: { src: Source; onTry: (q: string) => void }) {
  const remote = src.kind === 'remote'
  return (
    <div className="pre" data-box="B7a" data-kind={src.kind}>
      <span className="pre__tile">{remote ? <GlobeIcon className="size-7" /> : <BooksIcon className="size-7" />}</span>
      <p className="pre__code">{src.code}</p>
      <h3 className="pre__title">{fill(T.initialTitle, { label: src.label })}</h3>
      <p className="pre__text">{src.description}</p>
      {!remote && src.examples.length > 0 && <TryRow examples={src.examples} onTry={onTry} />}
    </div>
  )
}

function Searching({ remote }: { remote: boolean }) {
  return (
    <div data-box="B7a">
      <div className="searching">
        <span className="spin" aria-hidden />
        <p className="searching__title">{T.searchingTitle}</p>
        <p className="searching__text">{remote ? T.searchingRemote : T.searchingLocal}</p>
      </div>
      <ol className="recs recs--skeleton" aria-hidden>
        {[0, 1, 2].map((i) => (
          <li key={i} className="rec rec--skeleton">
            <span className="sk sk--n" />
            <div className="rec__body">
              <span className="sk sk--title" />
              <span className="sk sk--by" />
              <span className="sk sk--chips" />
            </div>
            <div className="rec__side">
              <span className="sk sk--act" />
            </div>
          </li>
        ))}
      </ol>
    </div>
  )
}

function Fail({ kind, onRetry, onLocal }: { kind: 'search' | 'offline' | 'remote'; onRetry: () => Promise<void>; onLocal: () => void }) {
  const title = kind === 'offline' ? T.offlineTitle : kind === 'remote' ? T.remoteTitle : T.failTitle
  const text = kind === 'offline' ? T.offlineText : kind === 'remote' ? T.remoteText : T.failText
  return (
    <div className={`callout callout--${kind === 'remote' ? 'warn' : 'crit'} fail`} data-box="B7b" role="alert">
      <p className="callout__head">
        {kind === 'offline' ? <OfflineIcon className="size-5" /> : kind === 'remote' ? <GlobeIcon className="size-5" /> : <AlertIcon className="size-5" />}
        {title}
      </p>
      <p className="callout__text">{text}</p>
      <div className="fail__acts">
        <GlassButton size="md" material="tinted" className={INK} onClick={() => void onRetry().catch(() => {})}>
          {T.retry}
        </GlassButton>
        {kind === 'remote' && (
          <GlassButton size="md" material="tinted" className={SOFT} onClick={onLocal}>
            {T.useLocal}
          </GlassButton>
        )}
      </div>
    </div>
  )
}

export function Pager({ label, ariaLabel, canPrev, canNext, busy, onPrev, onNext, className = SOFT }: {
  label: string; ariaLabel: string; canPrev: boolean; canNext: boolean; busy: boolean; onPrev: () => void; onNext: () => void; className?: string
}) {
  return (
    <GlassButtonGroup aria-label={ariaLabel} size="md" material="tinted" className={className}>
      <GlassButtonGroupItem disabled={!canPrev || busy} onClick={onPrev} aria-label={T.prev}>
        <ArrowLeftIcon />
      </GlassButtonGroupItem>
      <GlassButtonGroupText>{label}</GlassButtonGroupText>
      <GlassButtonGroupItem disabled={!canNext || busy} onClick={onNext} aria-label={T.next}>
        <ArrowRightIcon />
      </GlassButtonGroupItem>
    </GlassButtonGroup>
  )
}

export function RecordCard({
  rec, n, width, words, acts, demo, onQueue,
}: { rec: LibraryRecord; n: number; width: number; words: string[]; acts: Record<string, ActState>; demo: boolean; onQueue: (rec: LibraryRecord, a: Action) => void }) {
  const [copied, setCopied] = useState(false)
  const sources = rec.sources ?? [rec.source]
  const note = rec.actions.map((a) => acts[rec.key + '|' + a.id]).find((s) => s?.note)
  const st = (a: Action) => acts[rec.key + '|' + a.id]
  const inert = (e: React.MouseEvent<HTMLAnchorElement>) => demo && e.currentTarget.getAttribute('href')?.startsWith('#') && e.preventDefault()

  return (
    <li className="rec" data-box="B8" data-source={rec.source}>
      <span className="rec__n">{pad(n, width)}</span>
      <div className="rec__body">
        <h3 className="rec__title">
          <Hit text={rec.title} words={words} />
        </h3>
        <p className="rec__by" data-missing={rec.authors.length ? undefined : ''}>
          {rec.authors.length ? <Hit text={rec.authors.join(' · ')} words={words} /> : T.unknownAuthor}
        </p>
        <ul className="chips">
          {rec.year && <li className="chip">{rec.year}</li>}
          {rec.language && <li className="chip">{rec.language}</li>}
          {rec.format && <li className="chip chip--format">{rec.format}</li>}
          {rec.type && <li className="chip">{rec.type}</li>}
          {rec.batch && <li className="chip">{rec.batch}</li>}
          <li className={`chip ${rec.fileMapped ? 'chip--file' : 'chip--nofile'}`}>
            {rec.fileMapped ? <CheckIcon className="size-3.5" /> : <DashIcon className="size-3.5" />}
            {rec.fileMapped ? T.fileMapped : T.noFile}
          </li>
          {rec.source === 'D6' ? (
            <li className="chip chip--remote">
              <GlobeIcon className="size-3.5" />
              D6 · {T.remoteRecord}
            </li>
          ) : (
            <li className="chip chip--source">
              <span className="mono">{sources.join(' + ')}</span>· {T.localRecord}
            </li>
          )}
        </ul>
        {rec.checksum && (
          <p className="hash">
            <span className="hash__tag">{T.checksum}</span>
            <code className="hash__value">{rec.checksum}</code>
            <button
              type="button"
              className="hash__copy"
              aria-label={T.copy}
              onClick={() => {
                void navigator.clipboard?.writeText(rec.checksum!).catch(() => {})
                setCopied(true)
                window.setTimeout(() => setCopied(false), 1400)
              }}
            >
              {copied ? <CheckIcon className="size-3.5" /> : <CopyIcon className="size-3.5" />}
              <span>{copied ? T.copied : ''}</span>
            </button>
          </p>
        )}
        {rec.note && <p className="rec__note">{rec.note}</p>}
      </div>

      <div className="rec__side">
        <div className="acts" data-box="B8a">
          {rec.actions.map((a) =>
            a.kind === 'open' ? (
              <GlassButton key={a.id} asChild size="md" material="tinted" className={TONE[a.variant]} icon={<ExternalIcon />}>
                <a href={a.href} target="_blank" rel="noopener" onClick={inert}>
                  {a.label}
                </a>
              </GlassButton>
            ) : (
              <GlassButton
                key={a.id}
                size="md"
                material="tinted"
                className={TONE[a.variant]}
                icon={st(a)?.state === 'busy' ? <span className="spin" /> : <DownloadIcon />}
                iconPosition="start"
                disabled={st(a)?.state === 'busy'}
                data-queued={st(a)?.state === 'queued' ? '' : undefined}
                onClick={() => onQueue(rec, a)}
              >
                {st(a)?.state === 'busy' ? T.queuing : a.label}
              </GlassButton>
            ),
          )}
        </div>
        <p className="live" aria-live="polite" data-tone={note?.tone ?? (note?.note ? 'busy' : undefined)}>
          {note?.note && (
            <>
              {note.tone === 'crit' ? <AlertIcon className="size-3.5 shrink-0" /> : note.tone ? <CheckIcon className="size-3.5 shrink-0" /> : <span className="spin spin--sm" />}
              {note.note}
            </>
          )}
        </p>
      </div>

      {rec.links.length > 0 && (
        <p className="links" data-box="B8b">
          {rec.links.map((l) => (
            <a key={l.label} className="links__a" href={l.href} target={l.external ? '_blank' : undefined} rel={l.external ? 'noopener' : undefined} onClick={inert}>
              {l.label}
              {l.external && <ExternalIcon className="size-3.5" />}
            </a>
          ))}
        </p>
      )}
    </li>
  )
}
