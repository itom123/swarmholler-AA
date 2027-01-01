import type { SVGProps } from 'react'

type P = SVGProps<SVGSVGElement>

const base = (props: P) => ({
  viewBox: '0 0 24 24',
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: 1.75,
  strokeLinecap: 'round' as const,
  strokeLinejoin: 'round' as const,
  'aria-hidden': true,
  focusable: false,
  width: '1em',
  height: '1em',
  ...props,
})

export const SearchIcon = (p: P) => (
  <svg {...base(p)}>
    <circle cx="10.5" cy="10.5" r="6.5" />
    <path d="m15.5 15.5 4.5 4.5" />
  </svg>
)
export const SearchEmptyIcon = (p: P) => (
  <svg {...base(p)}>
    <circle cx="10.5" cy="10.5" r="6.5" />
    <path d="m15.5 15.5 4.5 4.5M8 10.5h5" />
  </svg>
)
export const DownloadIcon = (p: P) => (
  <svg {...base(p)}>
    <path d="M12 4v11" />
    <path d="m7.5 10.5 4.5 4.5 4.5-4.5" />
    <path d="M5 19.5h14" />
  </svg>
)
export const ExternalIcon = (p: P) => (
  <svg {...base(p)}>
    <path d="M8 16 17 7" />
    <path d="M9 7h8v8" />
  </svg>
)
export const CopyIcon = (p: P) => (
  <svg {...base(p)}>
    <rect x="8.5" y="8.5" width="11" height="11" rx="2.6" />
    <path d="M15.5 5.6A2.6 2.6 0 0 0 13 4.5H7.1a2.6 2.6 0 0 0-2.6 2.6V13a2.6 2.6 0 0 0 1.1 2.1" />
  </svg>
)
export const PlusIcon = (p: P) => (
  <svg {...base(p)}>
    <path d="M12 5.5v13M5.5 12h13" />
  </svg>
)
export const CheckIcon = (p: P) => (
  <svg {...base(p)}>
    <path d="m5 12.5 4.5 4.5L19 7.5" />
  </svg>
)
export const CloseIcon = (p: P) => (
  <svg {...base(p)}>
    <path d="m6.5 6.5 11 11M17.5 6.5l-11 11" />
  </svg>
)
export const GlobeIcon = (p: P) => (
  <svg {...base(p)}>
    <circle cx="12" cy="12" r="8.5" />
    <ellipse cx="12" cy="12" rx="3.75" ry="8.5" />
    <path d="M3.5 12h17" />
  </svg>
)
export const OfflineIcon = (p: P) => (
  <svg {...base(p)}>
    <path d="M4 4l16 16" />
    <path d="M8.6 8.9A9.8 9.8 0 0 0 4.5 11M19.5 11a9.8 9.8 0 0 0-6.4-2.9M7.7 14.4a5.6 5.6 0 0 1 5.8-1M12 18.5h.01" />
  </svg>
)
export const AlertIcon = (p: P) => (
  <svg {...base(p)}>
    <path d="M12 4.5 20.5 19h-17L12 4.5Z" />
    <path d="M12 10v4M12 16.8h.01" />
  </svg>
)
export const BooksIcon = (p: P) => (
  <svg {...base(p)}>
    <path d="M5 4.5h3.5v15H5zM8.5 6.5H12v13H8.5z" />
    <path d="m13.2 7.2 3.3-1 3.6 12.3-3.3 1z" />
  </svg>
)
export const CopiesIcon = (p: P) => (
  <svg {...base(p)}>
    <path d="m12 3.5 8.5 4.25L12 12 3.5 7.75Z" />
    <path d="m3.5 12 8.5 4.25L20.5 12" />
    <path d="m3.5 16.25 8.5 4.25 8.5-4.25" />
  </svg>
)
export const SignpostIcon = (p: P) => (
  <svg {...base(p)}>
    <path d="M12 3.5v1.75M12 11.25v9.25M8.5 20.5h7" />
    <path d="M5.5 5.25h10.75l3.25 3-3.25 3H5.5z" />
  </svg>
)
export const LocalIcon = (p: P) => (
  <svg {...base(p)}>
    <path d="M4 4v16M8.75 7v13M13.5 4v16" />
    <path d="m16.5 6.5 3.5 13.5" />
  </svg>
)
export const IndexIcon = (p: P) => (
  <svg {...base(p)}>
    <path d="M9.5 6h11M9.5 12h11M9.5 18h11" />
    <path d="M3.75 6h1.25M3.75 12h1.25M3.75 18h1.25" />
  </svg>
)
export const RefreshIcon = (p: P) => (
  <svg {...base(p)}>
    <path d="M19 8.5A7.5 7.5 0 1 0 20 14" />
    <path d="M19 4.5v4h-4" />
  </svg>
)
export const ArrowLeftIcon = (p: P) => (
  <svg {...base(p)}>
    <path d="M19 12H5M10.5 6.5 5 12l5.5 5.5" />
  </svg>
)
export const ArrowRightIcon = (p: P) => (
  <svg {...base(p)}>
    <path d="M5 12h14M13.5 6.5 19 12l-5.5 5.5" />
  </svg>
)
export const TrayIcon = (p: P) => (
  <svg {...base(p)}>
    <path d="M4 13.5 6.5 6h11l2.5 7.5v4a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-4Z" />
    <path d="M4 13.5h4.5l1.2 2h4.6l1.2-2H20" />
  </svg>
)
export const FileIcon = (p: P) => (
  <svg {...base(p)}>
    <path d="M7 3.5h6.5L18 8v12.5H7z" />
    <path d="M13.5 3.5V8H18" />
  </svg>
)
export const SlidersIcon = (p: P) => (
  <svg {...base(p)}>
    <path d="M4 7h9M17 7h3M4 17h3M11 17h9" />
    <circle cx="15" cy="7" r="2" />
    <circle cx="9" cy="17" r="2" />
  </svg>
)
export const GearIcon = (p: P) => (
  <svg {...base(p)}>
    <circle cx="12" cy="12" r="6.4" />
    <circle cx="12" cy="12" r="2.4" />
    <path d="M12 5.6V3M12 21v-2.6M5.6 12H3M21 12h-2.6M7.5 7.5 5.6 5.6M18.4 18.4l-1.9-1.9M7.5 16.5l-1.9 1.9M18.4 5.6l-1.9 1.9" />
  </svg>
)
export const BookIcon = (p: P) => (
  <svg {...base(p)}>
    <path d="M6 18.5V6a2.5 2.5 0 0 1 2.5-2.5H18v13H8a2 2 0 0 0 0 4h10v-4" />
  </svg>
)
export const JournalIcon = (p: P) => (
  <svg {...base(p)}>
    <path d="M5 4.5h11v13.5a1.5 1.5 0 0 0 3 0V9h-3" />
    <path d="M17.5 19.5H6.5A1.5 1.5 0 0 1 5 18V4.5M8 8.5h5M8 12h5M8 15.5h3" />
  </svg>
)
export const DocumentIcon = (p: P) => (
  <svg {...base(p)}>
    <path d="M7 3.5h6.5L18 8v12.5H7z" />
    <path d="M13.5 3.5V8H18M10 12.5h5M10 16h5" />
  </svg>
)
export const FolderIcon = (p: P) => (
  <svg {...base(p)}>
    <path d="M3.5 7.5a2 2 0 0 1 2-2h4l2 2.5h7a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z" />
  </svg>
)
export const NotebookIcon = (p: P) => (
  <svg {...base(p)}>
    <rect x="4.5" y="3.5" width="15" height="17" rx="3" />
    <path d="M9 3.5v17M13 8.5h3" />
  </svg>
)

export const RepositoryIcon = (p: P) => (
  <svg {...base(p)}>
    <circle cx="6" cy="5.5" r="2.25" />
    <circle cx="18" cy="5.5" r="2.25" />
    <circle cx="12" cy="18.5" r="2.25" />
    <path d="M6 7.75V9a3 3 0 0 0 3 3h6a3 3 0 0 0 3-3V7.75M12 12v4.25" />
  </svg>
)
export const MediaIcon = (p: P) => (
  <svg {...base(p)}>
    <rect x="3.5" y="5.5" width="17" height="13" rx="2.5" />
    <path d="m10.5 9.5 4 2.5-4 2.5z" />
  </svg>
)
export const ImageIcon = (p: P) => (
  <svg {...base(p)}>
    <rect x="3.5" y="4.5" width="17" height="15" rx="2.5" />
    <circle cx="9" cy="10" r="1.5" />
    <path d="m5 18 5-4.5 3.5 3 2.5-2 4 3.5" />
  </svg>
)
export const PersonIcon = (p: P) => (
  <svg {...base(p)}>
    <circle cx="12" cy="8.5" r="4" />
    <path d="M4.5 20c.9-3.7 3.8-5.5 7.5-5.5s6.6 1.8 7.5 5.5" />
  </svg>
)
export const ShieldIcon = (p: P) => (
  <svg {...base(p)}>
    <path d="M12 3.5 19 6v5.5c0 4.2-2.8 7.4-7 9-4.2-1.6-7-4.8-7-9V6l7-2.5Z" />
    <path d="m9 11.8 2.2 2.2 4-4.2" />
  </svg>
)
export const MoreIcon = (p: P) => (
  <svg {...base(p)} fill="currentColor" stroke="none">
    <circle cx="5.5" cy="12" r="1.8" />
    <circle cx="12" cy="12" r="1.8" />
    <circle cx="18.5" cy="12" r="1.8" />
  </svg>
)
export const ClearIcon = (p: P) => (
  <svg {...base(p)} stroke="none">
    <circle cx="12" cy="12" r="9" fill="currentColor" />
    <path d="m9 9 6 6M15 9l-6 6" stroke="var(--field-clear-mark, #fff)" strokeWidth="1.9" strokeLinecap="round" />
  </svg>
)
export const EyeIcon = (p: P) => (
  <svg {...base(p)}>
    <path d="M2.8 12c2.2-4 5.3-6 9.2-6s7 2 9.2 6c-2.2 4-5.3 6-9.2 6s-7-2-9.2-6Z" />
    <circle cx="12" cy="12" r="2.8" />
  </svg>
)
export const EyeOffIcon = (p: P) => (
  <svg {...base(p)}>
    <path d="M9.7 6.3A9.5 9.5 0 0 1 12 6c3.9 0 7 2 9.2 6a14.5 14.5 0 0 1-2.3 3.1M6.3 7.9A14.3 14.3 0 0 0 2.8 12c2.2 4 5.3 6 9.2 6a9.3 9.3 0 0 0 4.5-1.1" />
    <path d="M10 10.1a2.8 2.8 0 0 0 3.9 3.9M4 4l16 16" />
  </svg>
)
export const ChevronRightIcon = (p: P) => (
  <svg {...base(p)}>
    <path d="m9.5 6 6 6-6 6" />
  </svg>
)
