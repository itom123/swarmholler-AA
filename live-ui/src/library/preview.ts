/**
 * PROTOTYPE ONLY · deep links for review: index.html?preview=<name>&boxes=1&d7=1&theme=dark
 * The pack's names are kept (default, results, none, error, offline, remote, jobs-active, jobs-ready);
 * the rest show states the glass design adds. Each preview sets the simulated service, then replays
 * what a person would do, so the picture is real behaviour. The live build never imports this file.
 */
import { createDemoService, type DemoOptions } from './demo-service'
import type { Adapter, Job } from './types'

export const PREVIEWS: { name: string; label: string; pack?: true }[] = [
  { name: 'default', label: 'Default / empty', pack: true },
  { name: 'results', label: 'Results', pack: true },
  { name: 'none', label: 'No matches', pack: true },
  { name: 'error', label: 'Search error', pack: true },
  { name: 'offline', label: 'Offline', pack: true },
  { name: 'remote', label: 'Remote D6', pack: true },
  { name: 'jobs-active', label: 'Active jobs', pack: true },
  { name: 'jobs-ready', label: 'Ready + failed', pack: true },
  { name: 'busy', label: 'Searching' },
  { name: 'stale', label: 'Changed after search' },
  { name: 'page2', label: 'Page 2' },
  { name: 'fields', label: 'Title and author open' },
  { name: 'queued', label: 'Record queued' },
  { name: 'remote-results', label: 'D6 results' },
  { name: 'remote-down', label: 'D6 unavailable' },
  { name: 'keep', label: 'Retention off' },
  { name: 'scrolled', label: 'Frozen bar + chip' },
]

const MB = 1048576

function readyFailedCleared(keep = false): Job[] {
  const now = Date.now()
  return [
    { id: 'P1', title: 'Sample record 01 — ready to save', mode: 'File', status: 'ready', total: 18 * MB, loaded: 18 * MB, clears_at: keep ? null : now + (23 * 60 + 58) * 60_000, file_url: '#file' },
    { id: 'P2', title: 'Sample record 02 — failed placeholder', mode: 'File', status: 'failed', total: 24 * MB, loaded: 0.62 * 24 * MB, error: 'Transfer failed — demo error text', stage: 'Retry from the result card when ready.' },
    { id: 'P3', title: 'Sample record 04 — cleared placeholder', mode: 'Alternate', status: 'expired', total: 9 * MB, loaded: 0 },
  ]
}

const ACTIVE_SEED: DemoOptions['seedJobs'] = [
  ['Sample record 01 — active transfer', 'File', 5200],
  ['Sample record 02 — preparing placeholder with a deliberately long title', 'File', 1000, 'Checking the local file mapping'],
  ['Sample record 03', 'Alternate', 0],
]

export function previewService(name: string, d7: boolean): Adapter {
  const o: DemoOptions = { withD7: d7, latency: name ? 0 : undefined, remoteLatency: name ? 0 : undefined }
  if (name === 'busy') o.hang = true
  if (name === 'error') o.failSearch = true
  if (name === 'offline') o.offline = true
  if (name === 'remote-down') o.remoteDown = true
  if (name === 'jobs-active' || name === 'scrolled') o.seedJobs = ACTIVE_SEED
  if (name === 'jobs-ready') o.fixedJobs = readyFailedCleared()
  if (name === 'keep') {
    o.retentionHours = 0
    o.fixedJobs = readyFailedCleared(true)
  }
  return createDemoService(o)
}

/** What main.tsx hands the page in prototype builds. */
export type PreviewPlan = { name: string; script: PreviewScript; d7: boolean; boxes: boolean; still: boolean }

export type PreviewScript = {
  source?: string
  q?: string
  title?: string
  author?: string
  fieldsOpen?: boolean
  showAllJobs?: boolean
  /** Press Search through the button, so it plays its own states. */
  search?: boolean
  then?: 'stale' | 'page2' | 'queue' | 'scroll'
}

export function previewScript(name: string): PreviewScript {
  switch (name) {
    case 'results':
    case 'busy':
    case 'error':
    case 'offline':
      return { q: 'sample record', search: true }
    case 'none':
      return { q: 'no match', search: true }
    case 'stale':
      return { q: 'demo query', search: true, then: 'stale' }
    case 'page2':
      return { q: 'sample record', search: true, then: 'page2' }
    case 'fields':
      return { q: 'sample record', title: 'short title', author: 'contributor', fieldsOpen: true, search: true }
    case 'queued':
      return { q: 'sample record', search: true, then: 'queue' }
    case 'remote':
      return { source: 'D6' }
    case 'remote-results':
    case 'remote-down':
      return { source: 'D6', q: 'sample record', search: true }
    case 'keep':
      return { showAllJobs: true }
    case 'scrolled':
      return { q: 'sample record', search: true, then: 'scroll' }
    default:
      return {}
  }
}
