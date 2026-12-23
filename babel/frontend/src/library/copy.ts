export const T = {
  eyebrow: 'The Library of Babel',
  eyebrowRemote: 'Remote lookup',
  heading: 'Search local records',
  headingRemote: 'Search remote records',
  hintBefore: 'All words must match. Add ',
  hintStar: '*',
  hintAfter: ' after a stem for prefix search, or paste a full checksum.',
  sourceLabel: 'Source',
  sourceSoon: 'Under construction',
  sourceSoonTip: '{label} is under construction and can’t be selected yet.',
  sourceSoonMenu: '{label} · under construction',
  remoteNotice: 'This lookup is not local. Running a search sends the query to a remote service and may use account credits.',
  remoteHead: 'Leaves this library · may use credits',
  collection: 'Collection',
  format: 'Format',
  title: 'Title',
  author: 'Author',
  titlePlaceholder: 'Any title',
  authorPlaceholder: 'Any author',
  fieldsToggle: 'Title and author',
  clear: 'Clear',
  search: { idle: 'Search', pending: 'Searching', success: 'Searched', error: 'Try again' },

  status: {
    ready: 'Ready when you are.',
    readyRemote: 'Remote lookup runs only when you press Search.',
    typed: 'Ready. Press Search or Enter.',
    searching: 'Searching…',
    paging: 'Loading page {p}…',
    local: 'Showing {from}–{to} · local results',
    remote: 'Showing {from}–{to} · remote results',
    none: 'No matches',
    failed: 'Search failed',
    offline: 'Offline',
    remoteDown: 'Remote lookup unavailable',
    stale: 'Changed. Press Search to update; still showing {q}',
    cleared: 'Form cleared; still showing {q}',
    empty: 'Type a word first.',
  },

  online: 'Library online',
  offline: 'Library offline',
  onlineShort: 'Online',
  offlineShort: 'Offline',
  chipA11y: 'Downloads: {a} active, {r} recent. Show Downloads',

  downloads: 'Downloads',
  intro: 'Files are saved to the library host first. The bar below is live; when it’s full, the same file is sent to your device.',
  stages: ['Library host', 'Your device'],
  jobsEmpty: 'Nothing queued yet. Pick a record and its progress will appear here.',
  jobsEmptyTitle: 'Nothing queued yet',
  jobsEmptyText: 'Pick a record and its progress will appear here.',
  tip: 'Tip: choose a file-mapped result, then watch the live transfer in Downloads.',
  badgeActive: '{n} active',
  badgeRecent: '{n} recent',
  showAll: 'Show all {n}',
  showFewer: 'Show fewer',
  clearAll: 'Clear all',
  clearFinished: 'Clear finished',
  clearing: 'Clearing…',
  cancel: 'Cancel',
  cancelling: 'Cancelling…',
  clearConfirmTitle: 'Remove finished downloads?',
  clearConfirmText: 'This removes {n} finished entries from Downloads. {u} ready files have not been saved to a device and will be deleted from the library host too.',
  clearConfirmTextOne: 'This removes {n} finished entries from Downloads. 1 ready file has not been saved to a device and will be deleted from the library host too.',
  clearConfirmYes: 'Remove finished',
  clearConfirmNo: 'Keep them',
  torrentNotice: 'Torrent downloads come from other people’s copies, so speed rises and falls with how many seeds are online. ETA is only an estimate; larger files automatically get more time before a timeout. You can keep using this page while it runs.',
  torrentStage: 'Shared torrent · speed varies with seeders online',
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
    verifying: 'Verifying the file',
    converting: 'Converting for the device',
    ready: 'Ready on the library host · auto-clears in {left}',
    readyKeep: 'Ready on the library host',
    failed: 'Transfer failed',
    expired: 'Removed from the library host',
  },
  removed: 'Removed',
  saveFile: 'Save file',
  demoSave: 'Prototype: no file is written.',
  retention: 'Ready files are served from downloads on the library host and auto-clear 24 hours after the last completed device download. Large files can resume if the connection drops.',
  retentionHours: 'Ready files are served from downloads on the library host and auto-clear {h} hours after the last completed device download. Large files can resume if the connection drops.',
  retentionOff: 'Ready files are served from downloads on the library host and stay until you remove them. Large files can resume if the connection drops.',

  results: 'Results',
  indexHeading: 'Library index',
  indexMeta: '{n} records on this page · {src}',
  indexMetaOne: '1 record on this page · {src}',
  initialTitle: 'Search “{label}”',
  searchingTitle: 'Searching…',
  searchingLocal: 'Looking through local indexes…',
  searchingRemote: 'Contacting the remote lookup service…',
  tryLabel: 'Try',
  didYouMean: 'Did you mean',
  didYouMeanA11y: 'Search for {text} instead',
  noneSuggest: 'Search “{text}”',
  noneTitle: 'No matches in {src}',
  noneTitleQ: 'No matches for “{q}”',
  noneText: 'Every word has to match. Try fewer words, another spelling, or a prefix.',
  nonePrefix: 'Try {q}',
  noneCompact: 'No matches for “{q}” · {src}',
  noneCompactBare: 'No matches · {src}',
  clearSearch: 'Clear search',
  failTitle: 'The library search did not answer.',
  failText: 'Check your connection, then try again.',
  offlineTitle: 'The library service is offline.',
  offlineText: 'Check your connection, then search or transfer files again.',
  remoteTitle: 'The remote lookup did not answer.',
  remoteText: 'Local sources still work. Try again, or search All local instead.',
  retry: 'Try again',
  useLocal: 'Search All local',
  prev: 'Previous',
  next: 'Next',
  page: 'Page {p}',
  pageOfTotal: 'Page {p} of {n}',
  pageOf: 'Page {p} of {n}',
  pagesA11y: 'Result pages',
  indexPagesA11y: 'Library index pages',
  refreshAll: 'Refresh',
  refreshingAll: 'Refreshing…',
  refreshAllA11y: 'Refresh all results: library index and live catalogue',

  unknownAuthor: 'Unknown author',
  fileMapped: 'File mapped',
  noFile: 'No file mapped',
  localRecord: 'Local record',
  remoteRecord: 'Remote',
  checksum: 'Checksum',
  copy: 'Copy checksum',
  copied: 'Copied',
  queuing: 'Queuing…',
  note: {
    sending: 'Sending this download to the library host…',
    queued: 'Queued. Live progress is in Downloads; the file follows automatically when ready.',
    already: 'Already on the library host. Find it in Downloads.',
  },
  toast: {
    queued: 'Queued', ready: 'Ready on the library host', failed: 'Transfer failed', show: 'Show', notQueued: 'Not queued',
    cleared: 'Downloads cleared',
    clearedDescOne: 'Removed 1 finished entry from Downloads.',
    clearedDesc: 'Removed {n} finished entries from Downloads.',
    clearedDeletedOne: '1 ready file deleted from the library host.',
    clearedDeleted: '{f} ready files deleted from the library host.',
    clearedRemain: '{r} entries remain in Downloads.',
    clearedRemainOne: '1 entry remains in Downloads.',
    clearFailed: 'Could not clear Downloads',
    cancelFailed: 'Could not cancel the transfer',
  },

  footLeft: 'Runs on the library host. Member uploads stay there until their owner removes them; legacy transfers clear after 24 hours.',
  footRight: 'Reached over HTTPS. Every library feature is for approved members: sign in with your own account, or request an invitation.',

} as const

export function fill(template: string, vars: Record<string, string | number | null | undefined>) {
  return template.replace(/\{([a-z]+)\}/g, (m, k: string) => (vars[k] == null ? m : String(vars[k])))
}

export const pad = (n: number, w = 2) => String(n).padStart(w, '0')

export const mb = (bytes?: number) => ((bytes ?? 0) / 1048576).toFixed(1)

export function formatEta(seconds?: number | null) {
  if (seconds == null || !Number.isFinite(seconds)) return 'ETA estimating…'
  const s = Math.max(0, Math.ceil(seconds))
  if (s < 60) return `ETA ${s}s`
  const m = Math.floor(s / 60)
  if (m < 60) return s % 60 === 0 ? `ETA ${m}m` : `ETA ${m}m ${pad(s % 60)}s`
  return m % 60 === 0 ? `ETA ${Math.floor(m / 60)}h` : `ETA ${Math.floor(m / 60)}h ${pad(m % 60)}m`
}

export function countdown(ms: number) {
  const s = Math.max(0, Math.round(ms / 1000))
  if (s < 60) return `${s}s`
  const m = Math.floor(s / 60)
  if (m < 60) return `${m}m`
  return `${Math.floor(m / 60)}h ${pad(m % 60)}m`
}
