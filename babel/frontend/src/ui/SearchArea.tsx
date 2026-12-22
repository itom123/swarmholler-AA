/**
 * Box 01 · Search (brief B1–B5), in two parts that read as one box:
 *   SearchTop  — scrolls away: eyebrow, heading, hint (B2), source (B3), the phones' Title-and-author
 *                switch, and D6's remote options (B4). It sits on the page's colour field, so the clear
 *                glass of the tabs and selects has something to bend.
 *   SearchBar  — frozen (position: sticky; top: 0): query, title, author, Search (B5), the status line,
 *                the downloads chip and the connection mark (B10). Its background repeats the fixed colour
 *                field, so the page seems to run on behind it while results slide under.
 * B6 moved: the Try terms live in the result empty states, the tip in the Downloads empty state.
 */
import { forwardRef, useEffect, useState, type ReactNode } from 'react'
import { Field, FieldLabel } from '@ui-sdk/react/field'
import { GlassActionButton, GlassButton, GlassTabs } from '@/components/liquid-glass'
import { GlassInput } from '@/components/liquid-glass/glass-input'
import { GlassSelect } from '@/components/liquid-glass/glass-select'
import { T, fill } from '@/library/copy'
import type { Library } from '@/library/useLibrary'
import { PageHead } from '@/ui/kit'
import { CheckIcon, ConeIcon, DownloadIcon, GlobeIcon, SearchIcon, SlidersIcon } from './icons'

type TopProps = { lib: Library; fieldsOpen: boolean; onToggleFields: () => void; onSource: (code: string) => void }

export function SearchTop({ lib, fieldsOpen, onToggleFields, onSource }: TopProps) {
  const filled = (lib.form.title ? 1 : 0) + (lib.form.author ? 1 : 0)
  // Sources under construction stay visible but cannot be picked: a locked pill beside the tabs, a disabled menu row.
  const ready = lib.sources.filter((s) => !s.unavailable)
  const soon = lib.sources.filter((s) => s.unavailable)
  return (
    <div className="col" data-box="B1">
      <div data-box="B2">
        <PageHead
          id="lib-h1"
          title={lib.remote ? T.headingRemote : T.heading}
          lead={!lib.remote ? (
            <>
              {T.hintBefore}
              <strong>{T.hintStar}</strong>
              {T.hintAfter}
            </>
          ) : undefined}
        />
      </div>

      {/* B3 · source: the kit's travelling-lens tabs where 8 fit; one glass select on phones */}
      <div data-box="B3">
        <div className="mt-6 hidden md:flex md:flex-wrap md:items-center md:gap-2">
          <GlassTabs
            aria-label={T.sourceLabel}
            value={lib.source}
            onValueChange={onSource}
            size="md"
            options={ready.map((s) => ({
              value: s.code,
              label: s.label,
              icon: s.kind === 'remote' ? <GlobeIcon /> : undefined,
            }))}
          />
          {soon.map((s) => (
            <span key={s.code} className="src-soon" aria-disabled="true" title={fill(T.sourceSoonTip, { label: s.label })}>
              {s.kind === 'remote' && <GlobeIcon className="src-soon__src" />}
              <span>{s.label}</span>
              <span className="src-soon__tag">
                <ConeIcon />
                {T.sourceSoon}
              </span>
            </span>
          ))}
        </div>
        <div className="mt-5 md:hidden">
          <GlassSelect
            label={T.sourceLabel}
            value={lib.source}
            onValueChange={(v) => v && onSource(v)}
            options={lib.sources.map((s) => ({ value: s.code, label: s.unavailable ? fill(T.sourceSoonMenu, { label: s.label }) : s.label, disabled: !!s.unavailable }))}
            className="w-full"
          />
        </div>
      </div>
      <div className="mt-3 md:hidden">
        <GlassButton size="sm" icon={<SlidersIcon />} iconPosition="start" aria-expanded={fieldsOpen} aria-controls="lib-fields" onClick={onToggleFields}>
          {T.fieldsToggle}
          {filled ? ` (${filled})` : ''}
        </GlassButton>
      </div>

      {/* B4 · D6 only: not local, may cost credits */}
      {lib.remote && (
        <div className="mt-6 grid gap-4 md:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)_minmax(0,1fr)] md:items-end" data-box="B4">
          <div className="callout callout--warn md:self-stretch">
            <p className="callout__head">
              <GlobeIcon className="size-4" />
              {T.remoteHead}
            </p>
            <p className="callout__text">{T.remoteNotice}</p>
          </div>
          <GlassSelect
            label={T.collection}
            value={lib.form.collection}
            onValueChange={(v) => v && lib.setForm((f) => ({ ...f, collection: v }))}
            options={lib.remoteOptions.collection.map((o) => ({ value: o, label: o }))}
            className="w-full"
          />
          <GlassSelect
            label={T.format}
            value={lib.form.format}
            onValueChange={(v) => v && lib.setForm((f) => ({ ...f, format: v }))}
            options={lib.remoteOptions.format.map((o) => ({ value: o, label: o }))}
            className="w-full"
          />
        </div>
      )}
    </div>
  )
}

/** True from 768 px: phones drop the query's clear droplet so the words keep their room. */
function useWide() {
  const [wide, setWide] = useState(() => window.matchMedia('(min-width: 768px)').matches)
  useEffect(() => {
    const mq = window.matchMedia('(min-width: 768px)')
    const on = () => setWide(mq.matches)
    mq.addEventListener('change', on)
    return () => mq.removeEventListener('change', on)
  }, [])
  return wide
}

/** The Search button's colours once searched: ink with Signal Yellow on paper, Signal Yellow with ink on dark. */
export const SEARCHED_CLASS = 'bg-[#1d1d1f] text-[#ffd400] dark:bg-[#ffd400] dark:text-[#1d1d1f]'

type BarProps = { lib: Library; fieldsOpen: boolean; stuck: boolean; chip: ReactNode; status: ReactNode; onSearch: () => Promise<void> }

export const SearchBar = forwardRef<HTMLFormElement, BarProps>(function SearchBar({ lib, fieldsOpen, stuck, chip, status, onSearch }, ref) {
  const s = lib.src
  const set = (k: 'q' | 'title' | 'author') => (v: string) => lib.setForm((f) => ({ ...f, [k]: v }))
  const wide = useWide()
  return (
    <form
      ref={ref}
      id="lib-search"
      role="search"
      aria-labelledby="lib-h1"
      className="bar"
      data-box="B5"
      data-glass-layer=""
      data-stuck={stuck ? 'true' : 'false'}
      data-remote={lib.remote ? 'true' : 'false'}
      noValidate
      onSubmit={(e) => e.preventDefault()}
    >
      <div className="bar__band">
      <div className="col">
        <div className="bar__row">
          <Field className="bar__q relative">
            <FieldLabel className="field-tag">
              <span className="field-tag__code">{s.label}</span>
              <span className="field-tag__wide">{s.queryLabel}</span>
            </FieldLabel>
            <GlassInput
              size="lg"
              type="search"
              name="q"
              autoComplete="off"
              spellCheck={false}
              enterKeyHint="search"
              value={lib.form.q}
              onValueChange={set('q')}
              onKeyDown={(e) => {
                if (e.key === 'Escape' && lib.form.q) {
                  e.preventDefault()
                  set('q')('')
                }
              }}
              placeholder={s.placeholder ?? fill('Search {label}', { label: s.label })}
              clearable={wide}
              clearLabel={T.clear}
              start={<SearchIcon />}
              className="w-full"
            />
          </Field>

          {/* The screen's one action. resetKey: any change to the form returns it from Searched to Search. */}
          <div className="bar__go">
            <GlassActionButton
              type="submit"
              size="lg"
              resetKey={lib.formKey}
              material={lib.lit ? 'tinted' : 'clear'}
              className={lib.lit ? SEARCHED_CLASS : ''}
              disabled={lib.empty}
              pendingLabel={T.search.pending}
              successLabel={T.search.success}
              errorLabel={T.search.error}
              icon={<SearchIcon />}
              onAction={onSearch}
            >
              {T.search.idle}
            </GlassActionButton>
          </div>

          <div id="lib-fields" className="bar__fields" data-open={fieldsOpen ? 'true' : 'false'}>
            <Field className="relative">
              <FieldLabel className="field-tag">{T.title}</FieldLabel>
              <GlassInput size="lg" name="title" autoComplete="off" value={lib.form.title} onValueChange={set('title')} placeholder={T.titlePlaceholder} clearLabel={T.clear} className="w-full" />
            </Field>
            <Field className="relative">
              <FieldLabel className="field-tag">{T.author}</FieldLabel>
              <GlassInput size="lg" name="author" autoComplete="off" value={lib.form.author} onValueChange={set('author')} placeholder={T.authorPlaceholder} clearLabel={T.clear} className="w-full" />
            </Field>
          </div>
        </div>

        <div className="bar__status">
          {status}
          <div className="bar__end">
            {chip}
            <span className="conn" data-box="B10" data-state={lib.online ? 'online' : 'offline'} role="status">
              <span className="conn__dot" aria-hidden />
              <span className="conn__long">{lib.online ? T.online : T.offline}</span>
              <span className="conn__short" aria-hidden>
                {lib.online ? T.onlineShort : T.offlineShort}
              </span>
            </span>
          </div>
        </div>
      </div>
      </div>
    </form>
  )
})

/** In the frozen bar once Downloads has scrolled away: active count and share, or a tick for recent ones. */
export function DownloadChip({ active, recent, pct, onClick }: { active: number; recent: number; pct: number; onClick: () => void }) {
  return (
    <GlassButton size="sm" icon={active ? <DownloadIcon /> : <CheckIcon />} iconPosition="start" onClick={onClick} aria-label={fill(T.chipA11y, { a: active, r: recent })}>
      {active ? `${active} · ${pct}%` : String(recent)}
    </GlassButton>
  )
}
