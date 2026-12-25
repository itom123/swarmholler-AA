import { Field, FieldLabel } from '@ui-sdk/react/field'
import { GlassInput, type GlassInputProps } from '@/components/liquid-glass/glass-input'
import { ClearIcon, SearchIcon } from './icons'
import { useWide } from './use-wide'

const CONTROL_SHADOW = { shadow: 1, shadowSoftness: 1, shadowOffset: 1, shadowFlush: false }

export function GlassField(props: GlassInputProps) {
  return <GlassInput optics={CONTROL_SHADOW} {...props} />
}

function useClear(value: string, onChange: (value: string) => void) {
  const wide = useWide()
  const inside = !wide && value !== '' && (
    <button type="button" className="field-clear" aria-label="Clear" onClick={() => onChange('')}>
      <ClearIcon />
    </button>
  )
  return { wide, clear: { clearable: wide, clearLabel: 'Clear', end: inside || undefined } }
}

type SearchProps = { label: string; name: string; value: string; onChange: (value: string) => void; placeholder?: string; short?: string }

export function SearchField({ label, name, value, onChange, placeholder = label, short = placeholder }: SearchProps) {
  const { wide, clear } = useClear(value, onChange)
  return (
    <Field className="relative">
      <FieldLabel className="visually-hidden">{label}</FieldLabel>
      <GlassField
        {...clear}
        size="lg"
        type="search"
        name={name}
        autoComplete="off"
        spellCheck={false}
        enterKeyHint="search"
        value={value}
        onValueChange={onChange}
        onKeyDown={(event) => {
          if (event.key !== 'Escape' || !value) return
          event.preventDefault()
          onChange('')
        }}
        placeholder={wide ? placeholder : short}
        start={<SearchIcon />}
        className="w-full"
      />
    </Field>
  )
}

export function InlineField({ label, name, value, onChange }: { label: string; name: string; value: string; onChange: (value: string) => void }) {
  const { clear } = useClear(value, onChange)
  return (
    <Field className="relative">
      <FieldLabel className="visually-hidden">{label}</FieldLabel>
      <GlassField {...clear} size="lg" name={name} autoComplete="off" value={value} onValueChange={onChange} start={<span aria-hidden>{label}</span>} className="w-full" />
    </Field>
  )
}
