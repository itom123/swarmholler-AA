import type { ReactNode } from 'react'
import type { SectionId } from '@/library/section-spy'
import { NotebookIcon } from '@/views/notes/icons'
import { BooksIcon, CheckIcon, GlobeIcon, RepositoryIcon } from './icons'

export const SECTION_LOOK: Record<SectionId, { label: string; name: string; icon: ReactNode; tone: string }> = {
  'sec-library': { label: 'Local', name: 'Local library', icon: <CheckIcon />, tone: 'local' },
  'sec-notes': { label: 'Notes', name: 'Notes', icon: <NotebookIcon />, tone: 'notes' },
  'sec-github': { label: 'GitHub', name: 'GitHub repositories', icon: <RepositoryIcon />, tone: 'github' },
  'sec-zlib': { label: 'ZLIB', name: 'Source Z live catalogue', icon: <GlobeIcon />, tone: 'zlib' },
  'sec-index': { label: 'Index', name: 'Library index', icon: <BooksIcon />, tone: 'index' },
}
