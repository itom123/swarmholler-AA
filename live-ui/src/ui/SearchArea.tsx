import { forwardRef, type ReactNode } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { T, fill } from '@/library/copy'
import type { SpellSuggestion } from '@/library/types'
import type { Library } from '@/library/useLibrary'
import { ActionButton } from './ActionButton'
import { PageHead } from './parts'
import { InlineField, SearchField } from './GlassField'
import { OfflineIcon, SearchIcon, SlidersIcon } from './icons'
import { SEARCHED } from './tones'
import { useWide } from './use-wide'

type TopProps = { filter: ReactNode; fieldsOpen: boolean; onToggleFields: () => void }

export function SearchTop({ filter, fieldsOpen, onToggleFields }: TopProps) {
  return (
    <div className="col search-top">
      <PageHead id="lib-h1" title={T.heading} aside={(
        <>
          <GlassButton size="lg" className="fields-toggle w-12 !px-0" aria-label={T.fieldsToggle} aria-expanded={fieldsOpen} aria-controls="lib-fields" onClick={onToggleFields}>
            <SlidersIcon />
          </GlassButton>
          {filter}
        </>
      )} />
    </div>
  )
}

type BarProps = { lib: Library; fieldsOpen: boolean; stuck: boolean; status: ReactNode; onSearch: () => Promise<void>; onSuggest: (s: SpellSuggestion) => void }

export const SearchBar = forwardRef<HTMLFormElement, BarProps>(function SearchBar({ lib, fieldsOpen, stuck, status, onSearch, onSuggest }, ref) {
  const wide = useWide()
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
              <ActionButton
                type="submit"
                size="lg"
                resetKey={lib.formKey}
                material={lib.lit ? 'tinted' : 'clear'}
                className={lib.lit ? SEARCHED : ''}
                disabled={lib.empty}
                pendingLabel={T.search.pending}
                successLabel={T.search.success}
                errorLabel={T.search.error}
                icon={wide && <SearchIcon />}
                brief={!wide}
                onAction={onSearch}
              >
                {T.search.idle}
              </ActionButton>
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
