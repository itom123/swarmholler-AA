import type { ReactNode } from 'react'
import { Field, FieldDescription, FieldLabel } from '@ui-sdk/react/field'
import { A } from '@/app/router'
import { clothOf } from '@/library/cloth'
import { initials, type Visibility } from '@/proto/store'
import { GlassField } from './GlassField'
import { Chip, digits, type ChipTone } from './parts'

export * from './parts'

type TextFieldProps = {
  label: string
  name: string
  value: string
  onChange: (v: string) => void
  type?: 'text' | 'email' | 'password' | 'number'
  hint?: ReactNode
  error?: string | null
  required?: boolean
  marked?: boolean
  autoComplete?: string
  placeholder?: string
  end?: ReactNode
  suggested?: boolean
  className?: string
}

export function TextField({ label, name, value, onChange, type = 'text', hint, error, required, marked, autoComplete, placeholder, end, suggested, className = '' }: TextFieldProps) {
  const numeric = type === 'number'
  return (
    <Field className={`fld ${className}`} invalid={!!error} name={name}>
      <FieldLabel className="fld__label">
        {label}
        {marked && <span className="fld__req" aria-hidden> *</span>}
        {suggested && <SuggestedMark />}
      </FieldLabel>
      <GlassField
        size="lg"
        type={numeric ? 'text' : type}
        name={name}
        value={value}
        onValueChange={numeric ? (v: string) => onChange(digits(v)) : onChange}
        autoComplete={autoComplete ?? (numeric ? 'off' : undefined)}
        placeholder={placeholder}
        inputMode={numeric ? 'numeric' : undefined}
        required={required}
        end={end}
        clearable={false}
        className="w-full"
        aria-invalid={!!error || undefined}
      />
      {error ? <p className="fld__error" role="alert">{error}</p> : hint ? <FieldDescription className="fld__hint">{hint}</FieldDescription> : null}
    </Field>
  )
}

export function TextArea({ label, name, value, onChange, rows = 4, placeholder, optional, suggested, maxLength }: { label: string; name: string; value: string; onChange: (v: string) => void; rows?: number; placeholder?: string; optional?: boolean; suggested?: boolean; maxLength?: number }) {
  return (
    <div className="fld">
      <label className="fld__label" htmlFor={`ta-${name}`}>
        {label}
        {optional && <span className="fld__opt"> (optional)</span>}
        {suggested && <SuggestedMark />}
      </label>
      <textarea id={`ta-${name}`} className="ta" name={name} rows={rows} value={value} placeholder={placeholder} maxLength={maxLength} onChange={(e) => onChange(e.target.value)} />
    </div>
  )
}

export function SuggestedMark() {
  return <span className="sugg"><span aria-hidden>✦</span> Suggested</span>
}

export function Stat({ label, value, to, tone, meter }: { label: string; value: ReactNode; to?: string; tone?: ChipTone; meter?: ReactNode }) {
  const content = <><span className="stat__label">{label}</span><strong className="stat__value">{value}</strong>{meter}</>
  return to ? <A className="panel stat" data-tone={tone} to={to}>{content}</A> : <div className="panel stat" data-tone={tone}>{content}</div>
}

export function VisibilityChip({ visibility }: { visibility: Visibility }) {
  return <Chip tone={visibility === 'public' ? 'accent' : 'neutral'}>{visibility === 'public' ? 'Public' : 'Private'}</Chip>
}

export function Avatar({ name, size = 36 }: { name: string; size?: number }) {
  return (
    <span className="avatar" style={{ width: size, height: size, fontSize: Math.round(size * 0.38) }} aria-hidden>
      {initials(name)}
    </span>
  )
}

export function Monogram({ title, hue, size = 56, of }: { title: string; hue: number; size?: number; of?: string }) {
  const letters = title.replace(/[^A-Za-z0-9 ]/g, '').trim().split(/\s+/).slice(0, 2).map((w) => w[0] ?? '').join('').toUpperCase() || '·'
  return (
    <span className="mono-cover" data-cover={of} data-cloth={clothOf(hue)} style={{ width: size, height: Math.round(size * 1.36), fontSize: Math.max(11, Math.round(size * 0.26)) }} aria-hidden>
      {letters}
    </span>
  )
}

export function Notice({ tone = 'warn', title, children, action }: { tone?: 'warn' | 'crit' | 'info' | 'good'; title?: ReactNode; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className={`callout notice notice--${tone} callout--${tone}`} role={tone === 'crit' ? 'alert' : 'status'}>
      {title && <p className="callout__head">{title}</p>}
      {children && <div className="callout__text">{children}</div>}
      {action && <div className="notice__act">{action}</div>}
    </div>
  )
}
