import type { SectionId } from '@/library/section-spy'
import { CopiesIcon, GlobeIcon, IndexIcon, LocalIcon, NotebookIcon, RepositoryIcon, SignpostIcon } from './icons'
import type { SourceIcon, SourceTone } from './SourceOrb'

export type Orb = { tone: SourceTone; icon: SourceIcon }
type Look = Orb & { label: string; name: string; deep?: Orb }

export const PROQUEST_ORB: Orb = { tone: 'proquest', icon: SignpostIcon }

export const SECTION_LOOK: Record<SectionId, Look> = {
  'sec-library': { label: 'Local', name: 'Local library', icon: LocalIcon, tone: 'local' },
  'sec-notes': { label: 'Notes', name: 'Notes', icon: NotebookIcon, tone: 'notes' },
  'sec-github': { label: 'GitHub', name: 'GitHub repositories', icon: RepositoryIcon, tone: 'github' },
  'sec-zlib': { label: 'ZLIB', name: 'Source Z live catalogue', icon: GlobeIcon, tone: 'zlib' },
  'sec-copies': { label: 'Copies', name: 'Many Copies', icon: CopiesIcon, tone: 'copies', deep: PROQUEST_ORB },
  'sec-index': { label: 'Index', name: 'Library index', icon: IndexIcon, tone: 'index', deep: { tone: 'deep', icon: IndexIcon } },
}

export const orbOf = (id: SectionId, isDeep = false): Orb => (isDeep && SECTION_LOOK[id].deep) || SECTION_LOOK[id]
