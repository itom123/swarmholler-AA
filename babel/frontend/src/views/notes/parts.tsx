import type { ComponentType, SVGProps } from 'react'
import { NOTES } from '@/copy/notes'
import { isUnconfirmed, sheetOf, type NoteHit, type NoteKind } from '@/library/notes'
import { Hit } from '@/ui/Hit'
import { Chip } from '@/ui/parts'
import { MarkerIcon, PenIcon, ScribbleIcon, TypeIcon } from './icons'

export type Leaf = Pick<NoteHit, 'revision' | 'title' | 'format' | 'page'> & { sourcePage?: number | null }

const KINDS: Record<NoteKind, { name: string; Icon: ComponentType<SVGProps<SVGSVGElement>> }> = {
  typed: { name: NOTES.typed, Icon: TypeIcon },
  highlight: { name: NOTES.highlight, Icon: MarkerIcon },
  ink: { name: NOTES.ink, Icon: PenIcon },
}

export function nameOf(leaf: Leaf): string {
  const { look, number } = sheetOf(leaf)
  return NOTES.sheet[look](number)
}

export function Sheet({ leaf, possible = false }: { leaf: Leaf; possible?: boolean }) {
  const { look, number } = sheetOf(leaf)
  return (
    <span className="sheet" data-look={possible ? 'possible' : look} data-long={number > 999 || undefined} aria-hidden>
      <span className="sheet__n">{number}</span>
      {possible && <ScribbleIcon />}
    </span>
  )
}

export function Passage({ hit, words, whole = false }: { hit: NoteHit; words: string[]; whole?: boolean }) {
  const { name, Icon } = KINDS[hit.kind] ?? KINDS.typed
  return (
    <li className="passage" data-kind={hit.kind} data-whole={whole || undefined}>
      <span className="passage__kind" title={name}><Icon /><span className="visually-hidden">{name}</span></span>
      <span className="passage__text"><Hit text={whole ? hit.text : hit.snippet || hit.text} words={words} /></span>
      {isUnconfirmed(hit) && <span className="passage__mark"><Chip>{NOTES.machine}</Chip></span>}
    </li>
  )
}
