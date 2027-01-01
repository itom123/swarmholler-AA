import { useEffect, useState, type CSSProperties, type HTMLAttributes, type KeyboardEvent, type ReactNode } from 'react'
import { Field, FieldLabel } from '@ui-sdk/react/field'
import { Switch } from '@/components/liquid-glass/controls/Switch'
import { A } from '@/app/router'
import { fullStamp, stamp } from '@/library/time'
import { GlassField } from './GlassField'
import { ChevronRightIcon } from './icons'

const SITE = 'The Library of Babel'

export function useTitle(title: string | undefined) {
  useEffect(() => {
    document.title = title ? `${title} · ${SITE}` : SITE
  }, [title])
}

export function PageHead({ title, byline, aside, id }: { title: ReactNode; byline?: ReactNode; aside?: ReactNode; id?: string }) {
  useTitle(typeof title === 'string' ? title : undefined)
  return (
    <header className="phead">
      <div className="phead__row">
        <h1 id={id} className="display">{title}</h1>
        {aside}
      </div>
      {byline && <p className="phead__byline">{byline}</p>}
    </header>
  )
}

export function Panel({ title, to, actions, toolbar, children, className = '', id }: { title?: ReactNode; to?: string; actions?: ReactNode; toolbar?: ReactNode; children?: ReactNode; className?: string; id?: string }) {
  const headId = id ? `${id}-title` : undefined
  return (
    <section className={`panel ${className}`} id={id} aria-labelledby={title ? headId : undefined}>
      {(title || actions || toolbar) && (
        <div className="panel__head">
          {toolbar}
          {title && <h2 className="panel__title" id={headId}>{to ? <A to={to}>{title}<ChevronRightIcon /></A> : title}</h2>}
          {actions && <div className="panel__actions">{actions}</div>}
        </div>
      )}
      {children && <div className="panel__body">{children}</div>}
    </section>
  )
}

export const digits = (value: string) => value.replace(/[^0-9]/g, '')
const amount = (value: string) => value.replace(',', '.').replace(/[^0-9.]/g, '').replace(/(\.\d{0,2}).*$/, '$1')

export function Rows({ children }: { children: ReactNode }) {
  return <div className="rows">{children}</div>
}

export function ValueRow({ label, children }: { label: string; children: ReactNode }) {
  return <div className="row"><span className="row__label">{label}</span><span className="row__value">{children}</span></div>
}

export function NumberSetting({ label, name, unit, money = false, saved, least = 0, most, never, disabled, onSave }: { label: string; name: string; unit?: string; money?: boolean; saved: number; least?: number; most: number; never?: string; disabled?: boolean; onSave: (value: number) => Promise<unknown> }) {
  const [typed, setTyped] = useState<string | null>(null)
  const shown = typed ?? (money ? saved.toFixed(2) : String(saved))
  const value = Number(shown)
  const wrong = shown === '' || !(value >= least && value <= most)
  const save = () => {
    if (typed === null || wrong) return
    if (value === saved) return setTyped(null)
    const done = () => setTyped((now) => (now === typed ? null : now))
    void onSave(value).then(done, done)
  }
  return (
    <Field className="row" name={name} invalid={wrong} disabled={disabled}>
      <FieldLabel className="row__label">{label}</FieldLabel>
      <GlassField
        size="md"
        name={name}
        value={shown}
        disabled={disabled}
        onValueChange={(next: string) => setTyped((money ? amount : digits)(next))}
        onBlur={save}
        onKeyDown={(event: KeyboardEvent<HTMLInputElement>) => {
          if (event.key === 'Enter') save()
          if (event.key === 'Escape') setTyped(null)
        }}
        inputMode={money ? 'decimal' : 'numeric'}
        autoComplete="off"
        clearable={false}
        start={money ? '$' : undefined}
        end={never && value === 0 && shown !== '' ? never : unit}
        className="row__field"
        aria-invalid={wrong || undefined}
      />
      {wrong && <p className="fld__error" role="alert">{`Enter a number from ${least} to ${most}.`}</p>}
    </Field>
  )
}

export function SwitchRow({ label, checked, onChange, disabled }: { label: string; checked: boolean; onChange: (checked: boolean) => void; disabled?: boolean }) {
  return (
    <div className="row row--switch">
      <Switch label={label} labelSide="left" checked={checked} onChange={onChange} disabled={disabled} color="#0a6cff" />
    </div>
  )
}

export type ChipTone = 'neutral' | 'accent' | 'good' | 'warn' | 'crit'

export function Chip({ children, tone = 'neutral', dot, title }: { children: ReactNode; tone?: ChipTone; dot?: boolean; title?: string }) {
  return (
    <span className="chip tchip" data-tone={tone} title={title}>
      {dot && <span className="tchip__dot" aria-hidden />}
      {children}
    </span>
  )
}

export function Empty({ icon, title, action }: { icon?: ReactNode; title: string; action?: ReactNode }) {
  return (
    <div className="empty">
      {icon && <span className="empty__tile" aria-hidden>{icon}</span>}
      <p className="empty__title">{title}</p>
      {action}
    </div>
  )
}

export function Meter({ label, share, ...rest }: { label: string; share: number | null } & HTMLAttributes<HTMLSpanElement>) {
  const known = share !== null
  return (
    <span className="meter" data-mode={known ? 'determinate' : 'indeterminate'} role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={known ? Math.round(share * 100) : undefined} style={{ '--p': share ?? 0 } as CSSProperties} {...rest}>
      <span className="meter__fill" />
    </span>
  )
}

export function Stamp({ at }: { at: number | null | undefined }) {
  const known = typeof at === 'number' && at > 0
  return known ? <time className="stamp" dateTime={new Date(at).toISOString()} title={fullStamp(at)}>{stamp(at)}</time> : <span className="stamp">{stamp(at)}</span>
}

export function Facts({ rows }: { rows: readonly (readonly [string, ReactNode])[] }) {
  return (
    <dl className="facts">
      {rows.map(([k, v]) => (
        <div key={k} className="facts__row">
          <dt>{k}</dt>
          <dd>{v}</dd>
        </div>
      ))}
    </dl>
  )
}
