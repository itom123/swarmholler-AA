import { forwardRef, memo, useMemo, useState, type ReactNode } from 'react'
import { GlassButton, GlassButtonGroup, GlassButtonGroupItem, GlassButtonGroupText } from '@/components/liquid-glass'
import { T, fill, pad } from '@/library/copy'
import type { Action, LibraryRecord, Source } from '@/library/types'
import type { ActState, Library } from '@/library/useLibrary'
import { AsciiGlitch } from './AsciiGlitch'
import { AlertIcon, ArrowLeftIcon, ArrowRightIcon, BooksIcon, CheckIcon, CloseIcon, CopyIcon, DashIcon, DownloadIcon, ExternalIcon, GlobeIcon, OfflineIcon } from './icons'

export const INK = 'bg-[#1d1d1f] text-white dark:bg-[#f5f5f7] dark:text-[#1d1d1f]'
export const SOFT = 'bg-black/[0.06] text-[#1d1d1f] dark:bg-white/10 dark:text-white'
const SECONDARY = 'bg-[#e8edf6] text-[#0b1f3f] ring-1 ring-inset ring-[#0b1f3f]/30 hover:bg-[#dbe5f5] dark:bg-white/[0.18] dark:text-white dark:ring-white/40 dark:hover:bg-white/[0.24]'
const GHOST = 'bg-[#f8f9fc] text-[#0b4aa2] ring-1 ring-inset ring-[#0a6cff]/50 hover:bg-[#eaf2ff] dark:bg-white/[0.10] dark:text-[#a8ccff] dark:ring-[#7ab8ff]/60 dark:hover:bg-white/[0.16]'
const TONE: Record<Action['variant'], string> = { primary: INK, secondary: SECONDARY, ghost: GHOST }

type Props = {
  lib: Library
  demo: boolean
  stillGlitch: boolean
  onTry: (q: string) => void
  onRetry: () => void
  onQueue: (rec: LibraryRecord, a: Action) => void
  onLocal: () => void
  liveQuery?: string
  liveEnabled?: boolean
  onLive?: () => void
}

export const Results = forwardRef<HTMLElement, Props>(function Results({ lib, demo, stillGlitch, onTry, onRetry, onQueue, onLocal, liveQuery = '', liveEnabled = false, onLive }, ref) {
  const { view, src } = lib
  const from = (view.page - 1) * view.pageSize
  const width = from + view.items.length > 99 ? 3 : 2
  const paged = view.phase === 'results' && !view.remote && (view.page > 1 || view.hasMore)
  const words = useMemo(() => wordsOf(view.shown ? [view.shown.q, view.shown.title, view.shown.author].join(' ') : ''), [view.shown])

  let count = '[ -- ]'
  if (view.phase === 'searching') count = '[ ·· ]'
  else if (view.phase === 'error') count = '[ × ]'
  else if (view.phase === 'none') count = '[ 0 ]'
  else if (view.phase === 'results') count = `[ ${pad(from + 1, width)}–${pad(from + view.items.length, width)}${view.remote ? ' · ' + T.remoteRecord.toUpperCase() : ''} ]`

  const pager = paged ? <Pager page={view.page} hasMore={view.hasMore} busy={view.paging} onPage={lib.goPage} /> : null

  return (
    <section ref={ref} id="lib-results" className="panel col" data-box="B7" aria-labelledby="lib-res-title" tabIndex={-1} data-phase={view.phase}>
      <header className="panel__head">
        <h2 id="lib-res-title" className="panel__title">
          <span className="idx">03</span>
          {T.results}
        </h2>
        <span className="count">{count}</span>
        {pager && <span className="ml-auto hidden md:block">{pager}</span>}
      </header>

      {view.phase === 'initial' && <Initial src={src} onTry={onTry} />}
      {view.phase === 'searching' && <Searching remote={lib.remote} />}
      {view.phase === 'error' && (
        <Fail kind={view.fail ?? 'search'} message={view.failMessage} status={view.failStatus} onRetry={onRetry} onLocal={onLocal} />
      )}
      {view.phase === 'none' && (
        <div className="none" data-box="B7b">
          <AsciiGlitch labels={T.noneArt} still={stillGlitch} />
          <p className="none__title">{T.noneTitle}</p>
          <p className="none__text">{T.noneText}</p>
          <div className="none__acts">
            <GlassButton size="md" material="tinted" className={SOFT} icon={<CloseIcon />} iconPosition="start" onClick={lib.clearAll}>
              {T.clearSearch}
            </GlassButton>
          </div>
          {src.examples.length > 0 && <TryRow examples={src.examples} onTry={onTry} />}
          {liveEnabled ? <div className="live-empty-action"><GlassButton size="md" material="tinted" className={INK} icon={<GlobeIcon />} iconPosition="start" onClick={onLive}>{liveQuery ? fill(T.live.searchFor, { q: liveQuery }) : T.live.searchAction}</GlassButton></div> : <p className="live-muted">{T.live.off}</p>}
        </div>
      )}
      {view.phase === 'results' && (
        <>
        <ol className="recs" data-paging={view.paging ? 'true' : 'false'} aria-busy={view.paging}>
          {view.items.map((rec, i) => (
            <RecordCard key={rec.key} rec={rec} n={from + i + 1} width={width} words={words} acts={lib.acts} demo={demo} onQueue={onQueue} />
          ))}
        </ol>
      </>)}
      {pager && <footer className="panel__foot">{pager}</footer>}
    </section>
  )
})

function wordsOf(q: string) {
  return q
    .toLowerCase()
    .split(/\s+/)
    .filter((w) => w && !/^checksum-\d+$/.test(w))
    .map((w) => w.replace(/\*$/, ''))
    .filter(Boolean)
}

function Hit({ text, words }: { text: string; words: string[] }) {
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

function Fail({ kind, message, status, onRetry, onLocal }: { kind: 'search' | 'offline' | 'remote'; message: string | null; status: number | null; onRetry: () => void; onLocal: () => void }) {
  const rejected = message != null
  const title = rejected ? T.rejectedTitle : kind === 'offline' ? T.offlineTitle : kind === 'remote' ? T.remoteTitle : T.failTitle
  const text = rejected ? message || T.rejectedText : kind === 'offline' ? T.offlineText : kind === 'remote' ? T.remoteText : T.failText
  const canRetry = !(kind === 'search' && status === 400)
  const tone = rejected ? 'warn' : kind === 'remote' ? 'warn' : 'crit'
  return (
    <div className={`callout callout--${tone} fail`} data-box="B7b" role="alert" data-rejected={rejected ? 'true' : undefined}>
      <p className="callout__head">
        {kind === 'offline' ? <OfflineIcon className="size-5" /> : kind === 'remote' && !rejected ? <GlobeIcon className="size-5" /> : <AlertIcon className="size-5" />}
        {title}
      </p>
      <p className="callout__text">{text}</p>
      <div className="fail__acts">
        {canRetry && (
          <GlassButton size="md" material="tinted" className={INK} onClick={onRetry}>
            {T.retry}
          </GlassButton>
        )}
        {kind === 'remote' && (
          <GlassButton size="md" material="tinted" className={SOFT} onClick={onLocal}>
            {T.useLocal}
          </GlassButton>
        )}
      </div>
    </div>
  )
}

function Pager({ page, hasMore, busy, onPage }: { page: number; hasMore: boolean; busy: boolean; onPage: (dir: number) => void }) {
  return (
    <GlassButtonGroup aria-label={T.pagesA11y} size="md" material="tinted" className={SOFT}>
      <GlassButtonGroupItem disabled={page <= 1 || busy} onClick={() => onPage(-1)} aria-label={T.prev}>
        <ArrowLeftIcon />
      </GlassButtonGroupItem>
      <GlassButtonGroupText>{fill(T.page, { p: page })}</GlassButtonGroupText>
      <GlassButtonGroupItem disabled={!hasMore || busy} onClick={() => onPage(1)} aria-label={T.next}>
        <ArrowRightIcon />
      </GlassButtonGroupItem>
    </GlassButtonGroup>
  )
}

async function copyPlainText(text: string): Promise<boolean> {
  if (navigator.clipboard && window.isSecureContext) {
    try {
      await navigator.clipboard.writeText(text)
      return true
    } catch {
    }
  }
  const area = document.createElement('textarea')
  area.value = text
  area.setAttribute('readonly', '')
  area.style.cssText = 'position:fixed;left:-9999px;top:0;opacity:0'
  document.body.appendChild(area)
  area.select()
  area.setSelectionRange(0, area.value.length)
  let ok = false
  try {
    ok = document.execCommand('copy')
  } catch {
    ok = false
  }
  area.remove()
  return ok
}

export const RecordCard = memo(function RecordCard({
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
          {typeof rec.seeders === 'number' && (
            <li className="chip">{rec.seeders} {rec.seeders === 1 ? 'seed' : 'seeds'}</li>
          )}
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
                const value = rec.checksum
                if (!value) return
                void copyPlainText(value).then((ok) => {
                  if (!ok) return
                  setCopied(true)
                  window.setTimeout(() => setCopied(false), 1400)
                })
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
})
