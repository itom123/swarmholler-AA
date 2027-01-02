import type { LiveAllowance, LiveLocalMatchState } from './live-types'

const pool = (a: LiveAllowance) => (a.pool_limit != null ? `${a.pool_remaining} of ${a.pool_limit}` : String(a.pool_remaining))

const LAST = 'uses the last live download today'

export const LZ = {
  title: 'ZLIB',
  privacy: 'Live search sends your words to the live sources, to Source Z through the library’s account, and keeps a copy of results on this computer. No local files are uploaded.',
  gotIt: 'Got it',
  searching: 'Searching the live catalogue…',
  pageOf: (page: number, total: number) => `Page ${page} of ${total}`,
  pagesA11y: 'Live catalogue pages',
  download: 'Download',
  open: 'Open',
  close: 'Close',
  cancel: 'Cancel',
  tryAgain: 'Try again',
  publisher: 'Publisher',
  year: 'Year',
  language: 'Language',
  format: 'Format',
  size: 'Size',
  rating: 'Rating',
  isbn: 'ISBN',
  empty: 'No matches',
  saved: (age: string) => (age ? `Saved ${age === 'now' ? 'just now' : `${age} ago`}` : 'Saved results'),
  off: 'Live search is turned off.',
  signedOut: 'The live source needs a new sign-in. Ask an admin.',
  network: 'The live catalogue can’t be reached right now.',
  busy: 'Another live download is finishing. Yours will start in a moment.',
  circuit: 'The live catalogue is taking a short break. Try again in a moment.',
  rateLimited: 'Wait a moment before searching live again.',
  timeout: 'The live search took too long.',
  unavailable: 'Live search is not available right now.',
  downloadsOff: 'Live downloads are turned off.',
  quotaOut: 'Today’s live downloads are used up.',
  quotaUnknown: 'may use a live download',
  zipUnsupported: 'ZIP not supported',
  queueBehind: 'Another live download is running. Yours starts right after it.',
  slotRetrying: 'Waiting for the other live download to finish…',
  why: {
    none: 'No downloads left today',
    off: 'Downloads are turned off',
    busy: 'The source is busy',
    signedOut: 'The source needs a new sign-in',
    silent: 'The source did not answer',
  },
  localLabel: { verified: '', catalogue: 'In local catalogue', possible: 'Possible local edition', none: '' } satisfies Record<LiveLocalMatchState, string>,
  left: (a: LiveAllowance) => {
    if (!a.unlimited) return `${a.remaining} left`
    return a.pool_known && a.pool_remaining != null ? `${a.pool_remaining} left` : ''
  },
  allowanceLeft: (a: LiveAllowance) => {
    const shared = a.pool_known && a.pool_remaining != null ? `Library pool: ${pool(a)} left` : ''
    return [a.unlimited ? '' : `Yours: ${a.remaining} of ${a.limit} left today`, shared].filter(Boolean).join(' · ')
  },
  allowanceUse: (a: LiveAllowance) => {
    const left = a.unlimited ? a.pool_remaining : a.remaining
    return left == null ? '' : left === 1 ? LAST : `uses 1 of ${left} left today`
  },
  last: LAST,
  confirmTitle: {
    read: (title: string) => `Read “${title}”?`,
    add: (title: string) => `Add “${title}” to your vault?`,
    download: (title: string) => `Download “${title}”?`,
  },
  host: {
    sources: 'Sources',
    title: 'Source Z',
    search: 'Search',
    downloads: 'Downloads',
    perMember: 'Downloads per member',
    perDay: 'a day',
    saved: 'Saved.',
    check: 'Check now',
    checked: 'Check complete.',
    cli: 'Command-line tool',
    installed: 'Installed',
    missing: 'Not found',
    health: 'Live source',
    reachable: 'Reachable',
    unreachable: 'Not reachable',
    notChecked: 'Not checked',
    cache: 'Saved searches',
    cacheSize: (searches: number, books: number, size: string) => `${searches} searches · ${books} books · ${size}`,
    paused: 'Paused until',
    clearCache: 'Clear saved searches',
    clearTitle: 'Clear saved searches?',
    clearText: 'Downloaded files stay.',
    clear: 'Clear',
    cleared: 'Saved searches cleared.',
    unavailable: 'Source Z did not answer',
    loading: 'Loading…',
    on: 'On',
    off: 'Off',
    searchOnly: 'Search only',
    pausedChip: 'Paused',
  },
} as const

export const MC = {
  title: 'Many Copies',
  books: 'Books',
  gutenberg: 'Gutenberg',
  articles: 'Articles',
  pagesA11y: 'Many Copies pages',
  openSite: 'Open on Many Copies',
  openText: (title: string) => `Open “${title}” on Project Gutenberg`,
  openRecord: (title: string) => `Open “${title}” on Many Copies`,
  trouble: {
    disabled: 'Many Copies is turned off.',
    rate_limited: 'Wait a moment before searching again.',
    circuit_open: 'Many Copies is taking a short break.',
    timeout: 'Many Copies took too long.',
    silent: 'Many Copies did not answer.',
  } as Record<string, string>,
  why: {
    disabled: 'Downloads are turned off',
    not_found: 'Not on Many Copies any more',
    too_large: 'This file is too large',
    full: 'Too many downloads at once',
    silent: 'The source did not answer',
  } as Record<string, string>,
} as const

export const PQ = {
  title: 'ProQuest Ebook Central',
  sign: 'ProQuest library copy',
  pagesA11y: 'ProQuest pages',
  all: 'All',
  downloadable: 'Downloadable',
  read: 'Read online',
  readBook: (title: string) => `Read “${title}” on ProQuest`,
  openSite: 'Open on ProQuest',
  trouble: {
    disabled: 'ProQuest is turned off.',
    signed_out: 'ProQuest needs a new sign-in. Ask an admin.',
    rate_limited: 'Wait a moment before searching again.',
    timeout: 'ProQuest took too long.',
    silent: 'ProQuest did not answer.',
  } as Record<string, string>,
  why: {
    disabled: 'Downloads are turned off',
    signed_out: 'ProQuest needs a new sign-in',
    not_found: 'Search for this book again',
    full: 'Too many downloads at once',
    read_only: 'Only for reading online',
    timeout: 'ProQuest took too long',
    silent: 'ProQuest did not answer',
  } as Record<string, string>,
} as const
