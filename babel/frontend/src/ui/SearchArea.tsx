import { forwardRef, type ReactNode } from 'react'
import { GlassActionButton, GlassButton } from '@/components/liquid-glass'
import { GlassSelect } from '@/components/liquid-glass/glass-select'
import { T, fill } from '@/library/copy'
import type { SpellSuggestion } from '@/library/types'
import type { Library } from '@/library/useLibrary'
import { PageHead } from './parts'
import { InlineField, SearchField } from './GlassField'
import { GlassStrip } from './GlassStrip'
import { ConeIcon, GlobeIcon, OfflineIcon, SearchIcon, SlidersIcon } from './icons'
import { SEARCHED } from './tones'

type TopProps = { lib: Library; fieldsOpen: boolean; filter: ReactNode; hasIndex: boolean; onToggleFields: () => void; onSource: (code: string) => void }

export function SearchTop({ lib, fieldsOpen, filter, hasIndex, onToggleFields, onSource }: TopProps) {
  const ready = lib.sources.filter((s) => !s.unavailable)
  const soon = lib.sources.filter((s) => s.unavailable)
  return (
    <div className="col">
      <PageHead id="lib-h1" title={T.heading} aside={filter} />

      <div className="sources">
        {hasIndex && <div className="sources__tabs">
          <GlassStrip
            aria-label={T.sourceLabel}
            value={lib.source}
            onValueChange={onSource}
            size="md"
            options={ready.map((s) => ({ value: s.code, label: s.label, icon: s.kind === 'remote' ? <GlobeIcon /> : undefined }))}
          />
          {soon.map((s) => (
            <span key={s.code} className="src-soon" role="img" aria-label={fill(T.sourceSoonTip, { label: s.label })} title={fill(T.sourceSoonTip, { label: s.label })}>
              {s.code}
              <ConeIcon />
            </span>
          ))}
        </div>}
        {hasIndex && <GlassSelect
          label={T.sourceLabel}
          value={lib.source}
          onValueChange={(v) => v && onSource(v)}
          options={lib.sources.map((s) => ({ value: s.code, label: s.unavailable ? fill(T.sourceSoonMenu, { label: s.label }) : s.label, disabled: !!s.unavailable }))}
          className="sources__select"
        />}
        <GlassButton size="lg" className="sources__fields w-12 !px-0" aria-label={T.fieldsToggle} aria-expanded={fieldsOpen} aria-controls="lib-fields" onClick={onToggleFields}>
          <SlidersIcon />
        </GlassButton>
      </div>

      {hasIndex && lib.remote && (
        <div className="remote">
          <p className="callout callout--warn callout__head"><GlobeIcon className="size-4" />{T.remoteHead}</p>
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

type BarProps = { lib: Library; fieldsOpen: boolean; stuck: boolean; status: ReactNode; onSearch: () => Promise<void>; onSuggest: (s: SpellSuggestion) => void }

export const SearchBar = forwardRef<HTMLFormElement, BarProps>(function SearchBar({ lib, fieldsOpen, stuck, status, onSearch, onSuggest }, ref) {
  const set = (k: 'q' | 'title' | 'author') => (v: string) => lib.setForm((f) => ({ ...f, [k]: v }))
  return (
    <form
      ref={ref}
      id="lib-search"
      role="search"
      aria-labelledby="lib-h1"
      className="bar"

      data-stuck={stuck ? 'true' : 'false'}
      noValidate
      onSubmit={(e) => e.preventDefault()}
    >
      <div className="bar__band">
        <div className="col">
          <div className="bar__row">
            <SearchField label={`${lib.src.label}: ${lib.src.queryLabel}`} name="q" value={lib.form.q} onChange={set('q')} placeholder={lib.src.placeholder ?? lib.src.queryLabel} short="Title or author" />
            <div className="bar__go">
              <GlassActionButton
                type="submit"
                size="lg"
                resetKey={lib.formKey}
                material={lib.lit ? 'tinted' : 'clear'}
                className={lib.lit ? SEARCHED : ''}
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
              <InlineField label={T.title} name="title" value={lib.form.title} onChange={set('title')} />
              <InlineField label={T.author} name="author" value={lib.form.author} onChange={set('author')} />
            </div>
          </div>

          <div className="bar__status">
            {status}
            {lib.lit && lib.suggestion && <DidYouMean s={lib.suggestion} onSuggest={onSuggest} />}
            <div className="bar__end">
              {!lib.online && <span className="conn" role="status"><OfflineIcon />{T.offline}</span>}
            </div>
          </div>
        </div>
      </div>
    </form>
  )
})

function DidYouMean({ s, onSuggest }: { s: SpellSuggestion; onSuggest: (s: SpellSuggestion) => void }) {
  return (
    <p className="didyou" role="status">
      <span className="didyou__label">{T.didYouMean}</span>
      <GlassButton size="sm" className="didyou__btn" onClick={() => onSuggest(s)} aria-label={fill(T.didYouMeanA11y, { text: s.text })}>
        <span className="didyou__text">{s.text}</span>
      </GlassButton>
    </p>
  )
}
