/**
 * BRING-ONLINE SEAM · the only file the engineer writes.
 *
 * Fill each function with the request the existing page already makes, and map its response onto the
 * fields in `types.ts`. Nothing else in `src/` needs to change: the screen reads only these four calls.
 * Build with `npm run build:live` (see README.md): the live build never includes the prototype's
 * simulated service, sample records, preview links or Prototype controls.
 *
 * Privacy: do this in the private build. Never copy endpoints, real labels, hostnames or addresses back
 * into the design pack; this file stays a template there.
 *
 * Mapping notes
 * - sources(): the service's enabled-source list, in its order. code = D0–D7; kind = 'aggregate' (D0),
 *   'local' or 'remote' (D6, the only network-backed source); optional = true for D7, which appears only
 *   when the service enables it. remote_options keeps 4 collection and 8 format values. retention_hours
 *   is the auto-clear setting (0 keeps ready files until removed).
 * - search(): local sources return 40 per page and say whether another page exists (has_more); the
 *   remote lookup answers once, up to 60, has_more false, and runs only when the person presses Search
 *   (the screen guarantees that). Pass `signal` to fetch so a newer search cancels the older one.
 *   Throw an Error with code 'OFFLINE' when the local service does not answer, 'REMOTE_DOWN' when the
 *   remote lookup does not, and 'SEARCH_FAILED' otherwise.
 * - queue(): the existing queue/submit request. Resolve with already = true when the file is already on
 *   this PC. Reject with an Error whose message is the service's own text (shown under the buttons).
 * - jobs(): the existing job poll, at most 14, active before recent, newest first within each. Map status
 *   codes to queued | preparing | downloading | verifying | converting | ready | failed | expired, bytes to
 *   total/loaded, speed to bytes per second, ETA to seconds, the ready file's address to file_url and the
 *   auto-clear time to clears_at (ms). A rejection marks the local service offline (polled every 700 ms
 *   while a job is active, every 5 s otherwise).
 */
import type { Action, Adapter, LibraryRecord, QueueResult, RemoteOptions, SearchRequest, SearchResult, Source, Job } from './types'

function notWired(call: string): never {
  throw new Error(`live-adapter.ts: ${call}() is not wired yet`)
}

export function createLiveAdapter(): Adapter {
  return {
    async sources(): Promise<{ sources: Source[]; remote_options: RemoteOptions; retention_hours: number }> {
      return notWired('sources')
    },
    async search(_req: SearchRequest): Promise<SearchResult> {
      return notWired('search')
    },
    async queue(_record: LibraryRecord, _action: Action): Promise<QueueResult> {
      return notWired('queue')
    },
    async jobs(): Promise<{ retention_hours: number; jobs: Job[] }> {
      return notWired('jobs')
    },
  }
}
