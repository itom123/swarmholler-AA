/** Member-facing copy for Source Z live lookup, from the final copy deck. */
import type { LiveAllowance } from './live-types'

export const LZ = {
  off: 'Live catalogue search is turned off by the library operator.',
  privacy: 'Live search sends your words to Source Z through the library’s account and keeps a copy of results on this computer. No local files are uploaded.',
  gotIt: 'Got it',
  title: 'Source Z live catalogue',
  badgeAria: 'Source Z live result',
  refresh: 'Refresh',
  refreshing: 'Refreshing live results…',
  searching: 'Searching the live catalogue…',
  pageOf: (page: number, total: number) => `Page ${page} of ${total}`,
  pagesA11y: 'Live catalogue pages',
  details: 'Details',
  download: 'Download',
  close: 'Close live result details',
  unknownAuthor: 'Author not provided',
  publisher: 'Publisher',
  year: 'Year',
  language: 'Language',
  format: 'Format',
  size: 'Size',
  rating: 'Rating',
  isbn: 'ISBN',
  detailHeading: 'About this live result',
  noDetail: 'Only list information is available for this result.',
  provenance: 'A live result is metadata, not a guarantee that the book can be downloaded.',
  staleNote: (age: string) => `Showing saved live results from ${age} ago. Refresh to check availability.`,
  staleUnknown: 'Showing saved live results. Refresh to check availability.',
  cachedAge: (age: string) => `cached ${age} ago`,
  justNow: 'just now',
  unknownAge: 'an unknown time',
  empty: 'No books matched in the live catalogue.',
  emptyHint: 'Try a different title, author, or ISBN.',
  editSearch: 'Edit search',
  invalidQuery: 'Enter a title, author, ISBN, or keyword.',
  partialFail: 'Couldn’t load that live page. The page you were on is still here.',
  signedOut: 'Live source sign-in is needed. Ask the library operator to reconnect it.',
  signedOutAction: 'Live source sign-in is needed. Ask the library operator to reconnect it.',
  network: 'The live catalogue can’t be reached right now. Your local search still works.',
  busy: 'Another live download is finishing. Yours will start in a moment.',
  /** Shown in the confirmation while another member's download is running; never blocks the button. */
  queueBehind: (waiting: number) => waiting > 0
    ? `Other live downloads are running. Yours joins the queue (${waiting} waiting) and starts automatically.`
    : 'Another live download is running. Yours starts automatically right after it.',
  /** While the dialog retries an older library host that still answers "busy". */
  slotRetrying: 'Waiting for the other live download to finish…',
  circuit: 'The live catalogue is taking a short break. Try again in a moment.',
  rateLimited: 'Please wait a moment before searching live again.',
  timeout: 'The live search took too long. Your local search still works.',
  unavailable: 'Live search is not available on this library right now.',
  tryAgain: 'Try again',
  localVerified: 'In your library',
  localCatalogue: 'In local catalogue · no verified file',
  localPossible: 'Possible local edition',
  localVerifiedAria: 'Verified copy in your library',
  localExpl: {
    verified: 'A verified local file matches this live reference.',
    catalogue: 'A local catalogue record may match, but no verified file is linked.',
    possible: 'A local title looks similar, but this edition is not confirmed.',
    none: 'This result has no verified local copy in the library.',
  },
  openLocal: 'Open local copy',
  openSaved: 'Open saved copy',
  getBook: 'Download',
  downloadsOff: 'Downloads from the live catalogue are turned off by the library operator.',
  quotaOut: 'Today’s live downloads are used up.',
  quotaExhaustedShort: 'The daily live download allowance is used up.',
  quotaUnknown: 'Download allowance unknown',
  quotaUnknownWarn: 'Allowance could not be checked. This may use a live download.',
  quotaLine: 'Uses one of the library’s daily live downloads.',
  zipUnsupported: 'Collections (ZIP) can’t be downloaded yet, so no live download is used.',
  allowanceLeft: (a: LiveAllowance) => {
    if (a.unlimited) {
      if (a.pool_known && a.pool_remaining != null) {
        const pool = a.pool_limit != null ? `${a.pool_remaining} of ${a.pool_limit}` : String(a.pool_remaining)
        return `Your allowance: ∞ - Library pool: ${pool} left`
      }
      return 'Your allowance: ∞ live downloads'
    }
    if (a.remaining === 0) return 'No live downloads left today'
    if (a.pool_known && a.pool_remaining != null) {
      const pool = a.pool_limit != null ? `${a.pool_remaining} of ${a.pool_limit}` : String(a.pool_remaining)
      if (a.pool_limited) return `Library pool: ${pool} live downloads left today`
      return `Your allowance: ${a.remaining} of ${a.limit} left today - Library pool: ${pool} left`
    }
    return `Your allowance: ${a.remaining} of ${a.limit} live downloads left today`
  },
  allowanceUse: (a: LiveAllowance) => {
    if (a.unlimited) {
      return a.pool_known && a.pool_remaining != null
        ? `This uses one of the ${a.pool_remaining} live downloads left in the library today.`
        : 'This live download is unlimited for your admin account.'
    }
    if (a.remaining === 1) return 'This uses the last live download available today.'
    return a.pool_limited
      ? `This uses one of the ${a.remaining} live downloads left in the library today.`
      : `This uses one of your ${a.remaining} live downloads left today.`
  },
  confirmTitle: 'Download this book?',
  confirmBody: (title: string, format: string, size: string) => `Download “${title}” (${format}, ${size})?`,
  confirm: 'Download',
  cancel: 'Cancel',
  queueing: 'Starting download…',
  queuedNotice: 'This live download is in the Downloads panel.',
  alreadyLocal: 'This book is already in your library. No live download was used.',
  existingJob: 'This live download is already in progress.',
  quotaExceeded: 'Your live download limit for today has been reached.',
  jobQueued: 'Added to Downloads.',
  openDownloads: 'Open Downloads',
  fetchCaveat: 'Download availability is confirmed only when you fetch.',
} as const
