import type { ReactNode } from 'react'
import { GlassDropdownMenu, GlassDropdownMenuContent, GlassDropdownMenuItem, GlassDropdownMenuSeparator, GlassDropdownMenuTrigger } from '@/components/liquid-glass/glass-dropdown-menu'
import { MoreIcon } from './icons'

export type MenuEntry = { label: string; onSelect: () => void; destructive?: boolean; disabled?: boolean } | '-'

type Props = { label: string; entries: readonly (MenuEntry | false | null | undefined)[]; open?: boolean; onOpenChange?: (open: boolean) => void; disabled?: boolean; busy?: boolean; row?: boolean; main?: boolean; icon?: ReactNode }

export function menuItems(entries: Props['entries']): ReactNode[] {
  const present = entries.filter((entry): entry is MenuEntry => !!entry)
  const tidy = present.filter((entry, index) => entry !== '-' || (index > 0 && index < present.length - 1 && present[index - 1] !== '-'))
  return tidy.map((entry, index) => entry === '-'
    ? <GlassDropdownMenuSeparator key={`rule-${index}`} />
    : <GlassDropdownMenuItem key={entry.label} onSelect={entry.onSelect} destructive={entry.destructive} disabled={entry.disabled}>{entry.label}</GlassDropdownMenuItem>)
}

export function MoreMenu({ label, entries, open, onOpenChange, disabled, busy, row, main, icon }: Props) {
  const controlled = open === undefined ? {} : { open, onOpenChange: (next: boolean) => onOpenChange?.(next) }
  return (
    <GlassDropdownMenu {...controlled}>
      <GlassDropdownMenuTrigger className="more" aria-label={label} title={icon ? undefined : 'More'} disabled={disabled} aria-busy={busy || undefined} data-row={row ? '' : undefined} data-main={main ? '' : undefined}>
        {busy ? <span className="spin" /> : icon ?? <MoreIcon />}
      </GlassDropdownMenuTrigger>
      <GlassDropdownMenuContent align="end" className="more-menu">{menuItems(entries)}</GlassDropdownMenuContent>
    </GlassDropdownMenu>
  )
}
