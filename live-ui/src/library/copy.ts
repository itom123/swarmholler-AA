/**
 * Every interface string, in one place. Taken from spec/copy-deck.md; strings the glass design adds are
 * marked NEW and are listed in the copy deck too. `{q}` is the person's words (shown in quotes); other
 * `{names}` are filled in. Keep the pack's vocabulary: D-codes, All local, local index, remote lookup.
 */
export const T = {
  /* B1–B5 · search */
  eyebrow: 'The Library of Babel',
  eyebrowRemote: 'Remote lookup', // NEW: eyebrow while D6 is selected
  heading: 'Search local records',
  headingRemote: 'Search remote records', // NEW: heading while D6 is selected (keeps the layout still)
  hintBefore: 'All words must match. Add ',
  hintStar: '*',
  hintAfter: ' after a stem for prefix search, or paste a full checksum.',
  sourceLabel: 'Source',
  remoteNotice: 'This lookup is not local. Running a search sends the query to a remote service and may use account credits.',
  remoteHead: 'Leaves this library · may use credits', // NEW: heading of the D6 notice
  collection: 'Collection',
  format: 'Format',
  title: 'Title',
  author: 'Author',
  titlePlaceholder: 'Any title', // NEW
  authorPlaceholder: 'Any author', // NEW
  fieldsToggle: 'Title and author', // NEW: phones show these two fields on demand
  clear: 'Clear',
  search: { idle: 'Search', pending: 'Searching', success: 'Searched', error: 'Try again' }, // NEW: the button's four states

  /* status line (B7 status, shown in the frozen bar) */
  status: {
    ready: 'Ready when you are.',
    readyRemote: 'Remote lookup runs only when you press Search.',
    typed: 'Ready. Press Search or Enter.', // NEW
    searching: 'Searching…',
    paging: 'Loading page {p}…', // NEW
    local: 'Showing {from}–{to} · local results',
    remote: 'Showing {from}–{to} · remote results',
    none: 'No matches',
    failed: 'Search failed',
    offline: 'Offline',
    remoteDown: 'Remote lookup unavailable', // NEW
    stale: 'Changed. Press Search to update; still showing {q}', // NEW
    cleared: 'Form cleared; still showing {q}', // NEW
    empty: 'Type a word first.', // NEW
  },

  /* B10 · connection (moved into the frozen bar) */
  online: 'Library online',
  offline: 'Library offline',
  onlineShort: 'Online', // NEW: phones
  offlineShort: 'Offline', // NEW: phones
  chipA11y: 'Downloads: {a} active, {r} recent. Show Downloads', // NEW

  /* B9 · downloads */
  downloads: 'Downloads',
  intro: 'Files are saved to the library host first. The bar below is live; when it’s full, the same file is sent to your device.',
  torrentNotice: 'Torrent downloads come from other people’s copies, so speed rises and falls with how many seeds are online. ETA is only an estimate; larger files automatically get more time before a timeout. You can keep using this page while it runs.', // NEW: shown while a torrent job is active
  torrentStage: 'Shared torrent · speed varies with seeders online', // NEW: stage line under an active torrent's detail
  stages: ['Library host', 'Your device'], // NEW: the two-stage route drawn above the jobs
  jobsEmpty: 'Nothing queued yet. Pick a record and its progress will appear here.',
  jobsEmptyTitle: 'Nothing queued yet', // NEW: the empty state's title line
  jobsEmptyText: 'Pick a record and its progress will appear here.',
  tip: 'Tip: choose a file-mapped result, then watch the live transfer in Downloads.',
  badgeActive: '{n} active',
  badgeRecent: '{n} recent',
  showAll: 'Show all {n}', // NEW
  showFewer: 'Show fewer', // NEW
  clearAll: 'Clear all', // NEW
  clearFinished: 'Clear finished', // NEW
  clearing: 'Clearing…', // NEW
  cancel: 'Cancel', // NEW: stops one queued or active transfer
  cancelling: 'Cancelling…', // NEW
  clearConfirmTitle: 'Remove finished downloads?', // NEW: shown when a ready file was never saved to a device
  clearConfirmText: 'This removes {n} finished entries from Downloads. {u} ready files have not been saved to a device and will be deleted from the library host too.', // NEW
  clearConfirmTextOne: 'This removes {n} finished entries from Downloads. 1 ready file has not been saved to a device and will be deleted from the library host too.', // NEW
  clearConfirmYes: 'Remove finished', // NEW
  clearConfirmNo: 'Keep them', // NEW
  untitled: 'Untitled record',
  statusLabel: {
    queued: 'Queued',
    preparing: 'Preparing',
    downloading: 'Downloading',
    verifying: 'Verifying',
    converting: 'Converting',
    ready: 'Ready',
    failed: 'Failed',
    expired: 'Cleared',
  },
  detail: {
    queued: 'Queued on the library host',
    preparing: 'Preparing the transfer',
    downloading: '{done} MB / {total} MB · {speed} MB/s · {eta}',
    alternateDownloading: 'Working on the library host · {pct} — only the finished PDF is sent to your device', // NEW
    verifying: 'Verifying the file',
    converting: 'Converting for the device',
    ready: 'Ready on the library host · auto-clears in {left}',
    readyKeep: 'Ready on the library host', // NEW: retention off
    readyAlternate: 'PDF ready on the library host · {size} MB · auto-clears in {left}', // NEW
    readyAlternateKeep: 'PDF ready on the library host · {size} MB', // NEW
    failed: 'Transfer failed',
    expired: 'Removed from the library host',
  },
  removed: 'Removed',
  saveFile: 'Save file',
  demoSave: 'Prototype: no file is written.', // prototype only
  retention: 'Ready files are served from downloads on the library host and auto-clear 24 hours after the last completed device download. Large files can resume if the connection drops.',
  retentionHours: 'Ready files are served from downloads on the library host and auto-clear {h} hours after the last completed device download. Large files can resume if the connection drops.',
  retentionOff: 'Ready files are served from downloads on the library host and stay until you remove them. Large files can resume if the connection drops.',
  retentionAlt: 'Alternate copies are downloaded and unpacked on the library host. The large source archive is deleted immediately after extraction and is never offered to devices; the extracted PDF then follows the 24-hour device-download cleanup rule.',
  retentionAltHours: 'Alternate copies are downloaded and unpacked on the library host. The large source archive is deleted immediately after extraction and is never offered to devices; the extracted PDF then follows the {h}-hour device-download cleanup rule.',
  retentionAltOff: 'Alternate copies are downloaded and unpacked on the library host. The large source archive is deleted immediately after extraction and is never offered to devices; the extracted PDF stays until you remove it.',

  /* B7 · results */
  results: 'Results',
  initialTitle: 'Search “{label}”',
  searchingTitle: 'Searching…',
  searchingLocal: 'Looking through local indexes…',
  searchingRemote: 'Contacting the remote lookup service…',
  tryLabel: 'Try',
  noneTitle: 'Nothing matched that search.',
  noneText: 'Try fewer words, a different spelling, an author-only search, or a prefix such as sample*.',
  noneArt: ['NO MATCH', '0 RESULTS'], // NEW: the ASCII glitch (decorative)
  clearSearch: 'Clear search', // NEW
  failTitle: 'The library search did not answer.',
  failText: 'Check your connection, then try again.',
  rejectedTitle: 'The library search could not run.', // NEW: the service answered 4xx; its own message is shown below
  rejectedText: 'The service rejected the query.', // NEW: fallback when the service gives no reason
  offlineTitle: 'The library service is offline.',
  offlineText: 'Check your connection, then search or transfer files again.',
  remoteTitle: 'The remote lookup did not answer.', // NEW
  remoteText: 'Local sources still work. Try again, or search All local instead.', // NEW
  retry: 'Try again', // NEW
  useLocal: 'Search All local', // NEW
  prev: 'Previous',
  next: 'Next',
  page: 'Page {p}', // NEW
  pagesA11y: 'Result pages', // NEW

  /* B8 · record */
  unknownAuthor: 'Unknown author',
  fileMapped: 'File mapped',
  noFile: 'No file mapped',
  localRecord: 'Local record', // NEW: tail of the source chip
  remoteRecord: 'Remote', // NEW
  checksum: 'Checksum',
  copy: 'Copy checksum', // NEW
  copied: 'Copied', // NEW
  queuing: 'Queuing…',
  note: {
    sending: 'Sending this download to the library host…',
    queued: 'Queued. Live progress is in Downloads; the file follows automatically when ready.',
    already: 'Already on the library host. Find it in Downloads.', // NEW
  },
  toast: {
    queued: 'Queued',
    ready: 'Ready on the library host',
    failed: 'Transfer failed',
    show: 'Show',
    notQueued: 'Not queued',
    cleared: 'Downloads cleared', // NEW
    clearedActive: 'Finished downloads cleared; active transfers are still running.', // NEW
    clearedDescOne: 'Removed 1 finished entry from Downloads.', // NEW
    clearedDesc: 'Removed {n} finished entries from Downloads.', // NEW
    clearedDeletedOne: '1 ready file deleted from the library host.', // NEW: from the service's files_removed
    clearedDeleted: '{f} ready files deleted from the library host.', // NEW
    clearedRemain: '{r} entries remain in Downloads.', // NEW: from the service's remaining
    clearFailed: 'Could not clear Downloads', // NEW
    cancelled: 'Transfer cancelled', // NEW
    cancelFailed: 'Could not cancel the transfer', // NEW
    pageFailed: 'Could not load that page', // NEW
  }, // NEW

  /* NEW · Z-Library live lookup */
  live: {
    title: 'Z-Library live',
    searchAction: 'Search Z-Library live',
    searchFor: 'Search live for “{q}”',
    off: 'Live catalogue search is turned off by the library operator.',
    unavailable: 'Live search is not available on this library right now.',
    signedOut: 'Live source sign-in is needed. Ask the library operator to reconnect it.',
    network: 'Couldn’t reach the live catalogue. Local search still works.',
    busy: 'The live catalogue is busy. Try again in a moment.',
    rateLimited: 'Live search is briefly limited. Try again in a moment.',
    timeout: 'The live catalogue took too long to answer. Try again.',
    circuit: 'The live catalogue is temporarily paused. Try again in a moment.',
    searching: 'Searching the live catalogue…',
    refreshing: 'Refreshing…',
    loading: 'Loading live results…',
    empty: 'The live catalogue returned no books for this search.',
    emptyHint: 'Try including the author or editing your search.',
    editSearch: 'Edit search',
    tryAuthor: 'Try including the author',
    resultCount: '{n} results',
    page: 'page {page} of {total}',
    justNow: 'just now',
    cached: 'LIVE · CACHED {age}',
    cachedShort: 'LIVE · CACHED',
    stale: 'Cached · may be stale',
    refresh: 'Refresh',
    loadMore: 'Load more',
    loadingMore: 'Loading more…',
    localVerified: 'In your library',
    localCatalogue: 'In local catalogue · no verified file',
    localPossible: 'Possible local edition',
    localNone: 'Live only',
    provenance: 'This result came from Z-Library live. It is separate from the local catalogue.',
    entryHint: 'Not finding it here? Search today’s Z-Library catalogue. Live results are kept separate from the local catalogue.', // NEW
    cachedExplanation: 'This result is saved on this computer from an earlier live search.',
    staleExplanation: 'This saved result may have changed. Refresh live to check availability.',
    noDetail: 'More detail isn’t available right now. The list metadata is shown below.',
    openLocal: 'Open local copy',
    getBook: 'Get from Z-Library',
    downloadsOff: 'Live downloads are turned off by the library operator.',
    signedOutAction: 'Ask the library operator to reconnect the live source.',
    quotaOut: 'The daily live download allowance is used up. Try again later.',
    quotaUnknown: 'Allowance couldn’t be checked; this may use a download.',
    quotaAvailable: 'Downloads available today',
    confirmTitle: 'Fetch this book?',
    confirmBody: 'Fetch “{title}” ({format}, {size})?',
    quotaLine: 'Uses one of the library’s daily live downloads.',
    confirm: 'Fetch',
    cancel: 'Cancel',
    privacy: 'Live search sends your words to Z-Library through the library’s account and keeps a copy of results on this computer.',
    privacyDismiss: 'Understood',
    details: 'Details',
    close: 'Close',
    publisher: 'Publisher',
    year: 'Year',
    language: 'Language',
    format: 'Format',
    size: 'Size',
    rating: 'Rating',
    isbn: 'ISBN',
    authors: 'Authors',
    source: 'Source',
    status: 'Status',
    settings: 'Live source settings',
    adminTitle: 'Z-Library live settings',
    backToLibrary: 'Back to library',
    on: 'On',
    offLabel: 'Off',
    searchEnabled: 'Live search',
    downloadsEnabled: 'Live downloads',
    autoFallback: 'Search live automatically when local results are empty',
    adminUnavailable: 'Only the library host can open live source settings.',
    signedIn: 'Signed in',
    notSignedIn: 'Sign-in needed',
    terminalInstruction: 'Run zlib login in a terminal as the library operator. Never enter a password here.',
    checkNow: 'Check now',
    checking: 'Checking…',
    clearCache: 'Clear cache',
    clearCacheConfirm: 'Clear saved live search results? Fetched files stay in Downloads.',
    cacheCleared: 'Live search cache cleared.',
    quota: 'Quota',
    exactQuota: '{remaining} of {limit} remaining today',
    unknownQuota: 'Unknown',
    version: 'Version',
    binary: 'CLI',
    found: 'Found',
    missing: 'Not found',
    cache: 'Cache',
    books: '{n} books',
    queries: '{n} queries',
    recentEvents: 'Recent events',
    noEvents: 'No recent events.',
    eventAt: '{at} · {operation} · {outcome}',
    jobLabel: 'Z-Library live',
    jobQueued: 'Waiting for another live download to finish…',
    jobDownloading: 'Downloading from Z-Library live…',
    jobAmbiguous: 'The download was interrupted. It may have used one of the library’s daily live downloads.',
    jobSignIn: 'Live source sign-in expired. Ask the library operator to reconnect it.',
    jobReady: 'Saved to your library.',
  },

  /* B11 · footer */
  footLeft: 'Runs as a background service on the library host. No launcher window needs to stay open while transfers are active.',
  footRight: 'Reach it over HTTPS at https://library.a-v-a-n-t-g-a-r-d-e.com/ from anywhere. On the private network, use the HTTPS gateway on port 8443. Both ask for the shared library sign-in.',

} as const

export function fill(template: string, vars: Record<string, string | number | null | undefined>) {
  return template.replace(/\{([a-z]+)\}/g, (m, k: string) => (vars[k] == null ? m : String(vars[k])))
}

export const pad = (n: number, w = 2) => String(n).padStart(w, '0')

/** MB with one decimal, as the copy deck writes transfer amounts. */
export const mb = (bytes?: number) => ((bytes ?? 0) / 1048576).toFixed(1)

/** `8s`, `2m 05s`, `1h 10m`: download ETA, rounded up and never faked as 1s. */
export function formatEta(seconds?: number | null) {
  if (seconds == null || !Number.isFinite(seconds)) return 'estimating…'
  const s = Math.max(0, Math.ceil(seconds))
  if (s < 60) return `${s}s`
  const m = Math.floor(s / 60)
  if (m < 60) return s % 60 === 0 ? `${m}m` : `${m}m ${pad(s % 60)}s`
  return m % 60 === 0 ? `${Math.floor(m / 60)}h` : `${Math.floor(m / 60)}h ${pad(m % 60)}m`
}

/** `23h 58m`, `14m`, `40s`: the auto-clear countdown. */
export function countdown(ms: number) {
  const s = Math.max(0, Math.round(ms / 1000))
  if (s < 60) return `${s}s`
  const m = Math.floor(s / 60)
  if (m < 60) return `${m}m`
  return `${Math.floor(m / 60)}h ${pad(m % 60)}m`
}
