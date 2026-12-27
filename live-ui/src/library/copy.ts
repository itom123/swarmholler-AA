export const T = {
  eyebrow: 'The Library of Babel',
  skip: 'Skip to content',
  heading: 'Search',
  sourceLabel: 'Source',
  sourceSoonTip: '{label} is under construction',
  sourceSoonMenu: '{label} · under construction',
  remoteHead: 'Leaves this library · may use credits',
  collection: 'Collection',
  format: 'Format',
  title: 'Title',
  author: 'Author',
  fieldsToggle: 'Title and author',
  clear: 'Clear',
  search: { idle: 'Search', pending: 'Searching', success: 'Searched', error: 'Try again' },

  status: {
    searching: 'Searching…',
    paging: 'Loading page {p}…',
    shown: 'Showing {from} to {to}',
    none: 'No matches',
    failed: 'Search failed',
    stale: 'Changed. Press Search to update. Still showing {q}',
  },

  offline: 'Offline',
  chipA11y: 'Downloads: {a} active, {r} recent',

  downloads: 'Downloads',
  showAll: 'Show all {n}',
  showFewer: 'Show fewer',
  cancel: 'Cancel',
  clearConfirmTitle: 'Clear finished downloads?',
  clearConfirmText: '{u} ready files are not saved on a device yet. They will be deleted.',
  clearConfirmTextOne: '1 ready file is not saved on a device yet. It will be deleted.',
  untitled: 'Untitled',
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
    downloading: '{done} of {total} MB · {speed} MB/s · {eta}',
    ready: 'Ready · clears in {left}',
  },
  saveFile: 'Save',
  vault: {
    read: 'Read',
    add: 'Add to vault',
    download: 'Download',
    added: 'Added to your vault.',
    again: 'Try again',
    cancel: 'Cancel download',
    cancelA11y: 'Cancel {title}',
  },

  results: 'Results',
  recent: 'Recently added',
  sections: { local: 'Local', github: 'GitHub', index: 'Index' },
  filterSections: 'Sections to search',
  tryLabel: 'Suggested searches',
  didYouMean: 'Did you mean',
  didYouMeanA11y: 'Search for {text} instead',
  none: 'No matches',
  noneTitleQ: 'No matches for “{q}”',
  clearSearch: 'Clear search',
  refusedTitle: 'The search could not run',
  failTitle: 'The library search did not answer.',
  offlineTitle: 'The library service is offline.',
  remoteTitle: 'The remote lookup did not answer.',
  retry: 'Try again',
  useLocal: 'Search All local',
  prev: 'Previous',
  next: 'Next',
  page: 'Page {p}',
  pageOfTotal: 'Page {p} of {n}',
  indexPagesA11y: 'Library index pages',
  refreshAll: 'Refresh',
  refreshAllA11y: 'Refresh all results',
  moreA11y: 'More for {title}',

  copy: 'Copy checksum',
  copied: 'Checksum copied.',
  copyFailed: 'Could not copy.',
  noSeeds: 'No seeds',
  note: {
    sending: 'Queuing…',
    queued: 'In Downloads',
    already: 'Already in Downloads',
  },
  toast: {
    queued: 'Queued', ready: 'Ready', failed: 'Transfer failed', show: 'Show', notQueued: 'Not queued',
    cleared: 'Downloads cleared',
    clearFailed: 'Could not clear Downloads',
    cancelFailed: 'Could not cancel the transfer',
    pageFailed: 'That page did not load',
  },
} as const

export function fill(template: string, vars: Record<string, string | number | null | undefined>) {
  return template.replace(/\{([a-z]+)\}/g, (m, k: string) => (vars[k] == null ? m : String(vars[k])))
}

export const pad = (n: number, w = 2) => String(n).padStart(w, '0')

export const mb = (bytes?: number) => ((bytes ?? 0) / 1048576).toFixed(1)

export function formatEta(seconds?: number | null) {
  if (seconds == null || !Number.isFinite(seconds)) return 'estimating…'
  const s = Math.max(0, Math.ceil(seconds))
  if (s < 60) return `${s}s left`
  const m = Math.floor(s / 60)
  if (m < 60) return s % 60 === 0 ? `${m}m left` : `${m}m ${pad(s % 60)}s left`
  return m % 60 === 0 ? `${Math.floor(m / 60)}h left` : `${Math.floor(m / 60)}h ${pad(m % 60)}m left`
}

export function countdown(ms: number) {
  const s = Math.max(0, Math.round(ms / 1000))
  if (s < 60) return `${s}s`
  const m = Math.floor(s / 60)
  if (m < 60) return `${m}m`
  return `${Math.floor(m / 60)}h ${pad(m % 60)}m`
}
