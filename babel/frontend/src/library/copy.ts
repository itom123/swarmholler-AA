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
  stages: ['Library host', 'Your device'], // NEW: the two-stage route drawn above the jobs
  jobsEmpty: 'Nothing queued yet. Pick a record and its progress will appear here.',
  jobsEmptyTitle: 'Nothing queued yet', // NEW: the empty state's title line
  jobsEmptyText: 'Pick a record and its progress will appear here.',
  tip: 'Tip: choose a file-mapped result, then watch the live transfer in Downloads.',
  badgeActive: '{n} active',
  badgeRecent: '{n} recent',
  showAll: 'Show all {n}', // NEW
  showFewer: 'Show fewer', // NEW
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
    downloading: '{done} MB / {total} MB · {speed} MB/s · ETA {eta}s',
    verifying: 'Verifying the file',
    converting: 'Converting for the device',
    ready: 'Ready on the library host · auto-clears in {left}',
    readyKeep: 'Ready on the library host', // NEW: retention off
    failed: 'Transfer failed',
    expired: 'Removed from the library host',
  },
  removed: 'Removed',
  saveFile: 'Save file',
  demoSave: 'Prototype: no file is written.', // prototype only
  retention: 'Ready files are served from downloads on the library host and auto-clear 24 hours after the last completed device download. Large files can resume if the connection drops.',
  retentionHours: 'Ready files are served from downloads on the library host and auto-clear {h} hours after the last completed device download. Large files can resume if the connection drops.',
  retentionOff: 'Ready files are served from downloads on the library host and stay until you remove them. Large files can resume if the connection drops.',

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
  toast: { queued: 'Queued', ready: 'Ready on the library host', failed: 'Transfer failed', show: 'Show', notQueued: 'Not queued' }, // NEW

  /* B11 · footer */
  footLeft: 'Runs on the library host. Member uploads stay there until their owner removes them; legacy transfers clear after 24 hours.', // UPDATED for R1.8
  footRight: 'Reached over HTTPS. Every library feature is for approved members: sign in with your own account, or request an invitation.', // Operator decision #1: no visitor features

} as const

export function fill(template: string, vars: Record<string, string | number | null | undefined>) {
  return template.replace(/\{([a-z]+)\}/g, (m, k: string) => (vars[k] == null ? m : String(vars[k])))
}

export const pad = (n: number, w = 2) => String(n).padStart(w, '0')

/** MB with one decimal, as the copy deck writes transfer amounts. */
export const mb = (bytes?: number) => ((bytes ?? 0) / 1048576).toFixed(1)

/** `23h 58m`, `14m`, `40s`: the auto-clear countdown. */
export function countdown(ms: number) {
  const s = Math.max(0, Math.round(ms / 1000))
  if (s < 60) return `${s}s`
  const m = Math.floor(s / 60)
  if (m < 60) return `${m}m`
  return `${Math.floor(m / 60)}h ${pad(m % 60)}m`
}
