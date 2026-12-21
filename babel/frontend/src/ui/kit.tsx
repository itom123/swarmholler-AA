/**
 * Shared page primitives for the new screens. Plain panels and type from app.css + shell.css; every
 * interactive control is a Liquid Glass kit component (never CSS-imitated glass). Use these so member,
 * admin and access screens read as one family.
 */
import type { ReactNode } from 'react'
import { Field, FieldDescription, FieldLabel } from '@ui-sdk/react/field'
import { GlassInput } from '@/components/liquid-glass/glass-input'
import { initials } from '@/proto/store'

/** Eyebrow (`261216 · LABEL`), page heading and an optional lead line. `size="sm"` for dense/admin pages. */
export function PageHead({ title, lead, aside, id }: { label?: string; title: ReactNode; lead?: ReactNode; aside?: ReactNode; size?: 'sm' | 'md'; id?: string }) {
  return (
    <header className="phead">
      <div className="phead__row">
        <h1 id={id} className="display">
          {title}
        </h1>
        {aside}
      </div>
      {lead && <p className="phead__lead">{lead}</p>}
    </header>
  )
}

/** A plain rounded panel, optionally with a title row (actions sit at the end). */
export function Panel({ title, actions, children, className = '', id, labelledBy, tone }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; id?: string; labelledBy?: string; tone?: 'warn' | 'crit' | 'good' }) {
  const headId = id ? `${id}-title` : undefined
  return (
    <section className={`panel ${className}`} id={id} aria-labelledby={labelledBy ?? (title ? headId : undefined)} data-tone={tone}>
      {(title || actions) && (
        <div className="panel__head">
          {title && (
            <h2 className="panel__title" id={headId}>
              {title}
            </h2>
          )}
          {actions && <div className="panel__actions">{actions}</div>}
        </div>
      )}
      <div className="panel__body">{children}</div>
    </section>
  )
}

/** A narrow centred column for forms (sign-in, waiting list, register). */
export function Narrow({ children }: { children: ReactNode }) {
  return <div className="narrow">{children}</div>
}

type TextFieldProps = {
  label: string
  name: string
  value: string
  onChange: (v: string) => void
  type?: 'text' | 'email' | 'password' | 'search' | 'url' | 'number'
  hint?: ReactNode
  /** Inline error text; marks the field invalid (and the glass shakes once). */
  error?: string | null
  required?: boolean
  optional?: boolean
  autoComplete?: string
  placeholder?: string
  inputMode?: 'text' | 'email' | 'numeric' | 'url'
  end?: ReactNode
  disabled?: boolean
  maxLength?: number
  /** Marks a value the worker suggested ("✦ Suggested"). */
  suggested?: boolean
  className?: string
}

/**
 * Label above a full-width glass input, then hint or error.
 * `type="number"` renders a text input with the numeric keypad and digits only: no desktop spinner
 * beside the kit's clear button, no "e" / "-" input, and iOS shows the number pad.
 */
export function TextField({ label, name, value, onChange, type = 'text', hint, error, required, optional, autoComplete, placeholder, inputMode, end, disabled, maxLength, suggested, className = '' }: TextFieldProps) {
  const numeric = type === 'number'
  return (
    <Field className={`fld ${className}`} invalid={!!error} name={name} disabled={disabled}>
      <FieldLabel className="fld__label">
        {label}
        {required && <span className="fld__req" aria-hidden> *</span>}
        {optional && <span className="fld__opt"> (optional)</span>}
        {suggested && <SuggestedMark />}
      </FieldLabel>
      <GlassInput
        size="lg"
        type={numeric ? 'text' : type}
        name={name}
        value={value}
        onValueChange={numeric ? (v: string) => onChange(v.replace(/[^0-9]/g, '')) : onChange}
        autoComplete={autoComplete ?? (numeric ? 'off' : undefined)}
        placeholder={placeholder}
        inputMode={numeric ? 'numeric' : inputMode}
        required={required}
        maxLength={maxLength}
        end={end}
        clearable={type !== 'password'}
        clearLabel="Clear"
        className="w-full"
        aria-invalid={!!error || undefined}
      />
      {error ? (
        <p className="fld__error" role="alert">
          {error}
        </p>
      ) : hint ? (
        <FieldDescription className="fld__hint">{hint}</FieldDescription>
      ) : null}
    </Field>
  )
}

/** Multi-line text in a plain field (textareas are not glass in the kit). */
export function TextArea({ label, name, value, onChange, rows = 4, hint, optional, suggested, maxLength }: { label: string; name: string; value: string; onChange: (v: string) => void; rows?: number; hint?: ReactNode; optional?: boolean; suggested?: boolean; maxLength?: number }) {
  return (
    <div className="fld">
      <label className="fld__label" htmlFor={`ta-${name}`}>
        {label}
        {optional && <span className="fld__opt"> (optional)</span>}
        {suggested && <SuggestedMark />}
      </label>
      <textarea id={`ta-${name}`} className="ta" name={name} rows={rows} value={value} maxLength={maxLength} onChange={(e) => onChange(e.target.value)} />
      {hint && <p className="fld__hint">{hint}</p>}
    </div>
  )
}

export function SuggestedMark() {
  return (
    <span className="sugg" title="Suggested from the file — check before publishing.">
      <span aria-hidden>✦</span> Suggested
    </span>
  )
}

export type ChipTone = 'neutral' | 'accent' | 'good' | 'warn' | 'crit'

/** A small status/kind chip. Text always carries the meaning; tone only supports it. */
export function Chip({ children, tone = 'neutral', dot, title }: { children: ReactNode; tone?: ChipTone; dot?: boolean; title?: string }) {
  return (
    <span className="chip tchip" data-tone={tone} title={title}>
      {dot && <span className="tchip__dot" aria-hidden />}
      {children}
    </span>
  )
}

/** Initials avatar. */
export function Avatar({ name, size = 36 }: { name: string; size?: number }) {
  return (
    <span className="avatar" style={{ width: size, height: size, fontSize: Math.round(size * 0.38) }} aria-hidden>
      {initials(name)}
    </span>
  )
}

/** Generated monogram cover for an item without a cover image. */
export function Monogram({ title, hue, size = 56 }: { title: string; hue: number; size?: number }) {
  const letters = title.replace(/[^A-Za-z0-9 ]/g, '').trim().split(/\s+/).slice(0, 2).map((w) => w[0] ?? '').join('').toUpperCase() || '·'
  return (
    <span className="mono-cover" style={{ width: size, height: Math.round(size * 1.36), ['--hue' as string]: String(Math.round(hue)) }} aria-hidden>
      {letters}
    </span>
  )
}

/** Empty state: small tile, title, text, optional action. */
export function Empty({ icon, title, children, action }: { icon?: ReactNode; title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="empty">
      {icon && <span className="empty__tile">{icon}</span>}
      <p className="empty__title">{title}</p>
      {children && <p className="empty__text">{children}</p>}
      {action && <div className="empty__act">{action}</div>}
    </div>
  )
}

/** Inline notice in the existing callout style. */
export function Notice({ tone = 'warn', title, children, action }: { tone?: 'warn' | 'crit' | 'info' | 'good'; title?: ReactNode; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className={`callout notice notice--${tone}`} role={tone === 'crit' ? 'alert' : 'status'}>
      {title && <p className="callout__head">{title}</p>}
      {children && <div className="callout__text">{children}</div>}
      {action && <div className="notice__act">{action}</div>}
    </div>
  )
}

/** Key/value rows for detail pages and drawers. */
export function Facts({ rows }: { rows: [string, ReactNode][] }) {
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
