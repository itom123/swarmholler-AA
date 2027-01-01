import type { SectionId } from '@/library/section-spy'
import { CopiesIcon, GlobeIcon, IndexIcon, LocalIcon, NotebookIcon, RepositoryIcon } from './icons'
import type { SourceIcon, SourceTone } from './SourceOrb'

export const SECTION_LOOK: Record<SectionId, { label: string; name: string; icon: SourceIcon; tone: SourceTone }> = {
  'sec-library': { label: 'Local', name: 'Local library', icon: LocalIcon, tone: 'local' },
  'sec-notes': { label: 'Notes', name: 'Notes', icon: NotebookIcon, tone: 'notes' },
  'sec-github': { label: 'GitHub', name: 'GitHub repositories', icon: RepositoryIcon, tone: 'github' },
  'sec-zlib': { label: 'ZLIB', name: 'Source Z live catalogue', icon: GlobeIcon, tone: 'zlib' },
  'sec-copies': { label: 'Copies', name: 'Many Copies', icon: CopiesIcon, tone: 'copies' },
  'sec-proquest': { label: 'ProQuest', name: 'ProQuest Ebook Central', icon: CopiesIcon, tone: 'copies' },
  'sec-index': { label: 'Index', name: 'Library index', icon: IndexIcon, tone: 'index' },
}
