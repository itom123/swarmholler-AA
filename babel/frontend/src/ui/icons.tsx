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
    <path d="M3.5 12h17M12 3.5c2.5 2.4 3.6 5.2 3.6 8.5s-1.1 6.1-3.6 8.5c-2.5-2.4-3.6-5.2-3.6-8.5s1.1-6.1 3.6-8.5Z" />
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
export const InfoIcon = (p: P) => (
  <svg {...base(p)}>
    <circle cx="12" cy="12" r="8.5" />
    <path d="M12 11v5M12 8h.01" />
  </svg>
)
export const BooksIcon = (p: P) => (
  <svg {...base(p)}>
    <path d="M5 4.5h3.5v15H5zM8.5 6.5H12v13H8.5z" />
    <path d="m13.2 7.2 3.3-1 3.6 12.3-3.3 1z" />
  </svg>
)
export const ChevronIcon = (p: P) => (
  <svg {...base(p)}>
    <path d="m7 10 5 5 5-5" />
  </svg>
)
export const ConeIcon = (p: P) => (
  <svg {...base(p)}>
    <path d="M10 4h4l4 15H6z" />
    <path d="M8.7 9h6.6M7.3 14h9.4M3.5 19.5h17" />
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
export const CopyIcon = (p: P) => (
  <svg {...base(p)}>
    <rect x="8.5" y="8.5" width="11" height="11" rx="2.5" />
    <path d="M15.5 8.5V6.5a2 2 0 0 0-2-2h-7a2 2 0 0 0-2 2v7a2 2 0 0 0 2 2h2" />
  </svg>
)
export const PcIcon = (p: P) => (
  <svg {...base(p)}>
    <rect x="3.5" y="4.5" width="17" height="11" rx="2" />
    <path d="M9 19.5h6M12 15.5v4" />
  </svg>
)
export const PhoneIcon = (p: P) => (
  <svg {...base(p)}>
    <rect x="7" y="3.5" width="10" height="17" rx="2.5" />
    <path d="M11 17.5h2" />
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
export const DashIcon = (p: P) => (
  <svg {...base(p)}>
    <path d="M7 12h10" />
  </svg>
)
export const SlidersIcon = (p: P) => (
  <svg {...base(p)}>
    <path d="M4 7h9M17 7h3M4 17h3M11 17h9" />
    <circle cx="15" cy="7" r="2" />
    <circle cx="9" cy="17" r="2" />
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
