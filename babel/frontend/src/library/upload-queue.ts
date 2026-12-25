import { useSyncExternalStore } from 'react'
import { actions, type Kind, type UploadError } from '@/proto/store'

export type Upload = { id: number; name: string; kind: Kind; raw: File; progress: number; error?: UploadError }

let uploads: readonly Upload[] = []
let sending = false
let nextId = 1
const listeners = new Set<() => void>()

function show(next: readonly Upload[]) {
  uploads = next
  listeners.forEach((listener) => listener())
}
const change = (id: number, patch: Partial<Upload>) => show(uploads.map((entry) => (entry.id === id ? { ...entry, ...patch } : entry)))
const waiting = () => uploads.find((entry) => !entry.error)
const warn = (event: BeforeUnloadEvent) => event.preventDefault()

export async function uploadAll(files: readonly File[], kind: Kind): Promise<number> {
  show([...uploads.filter((entry) => !entry.error), ...files.map((raw) => ({ id: nextId++, name: raw.name, kind, raw, progress: 0 }))])
  if (sending) return 0
  sending = true
  window.addEventListener('beforeunload', warn)
  let sent = 0
  for (let entry = waiting(); entry; entry = waiting()) {
    const { id, name, raw } = entry
    const result = await actions.upload({ kind: entry.kind, file: { name, size: raw.size, raw }, visibility: 'private' }, (progress) => change(id, { progress }))
    if (result.ok) {
      sent += 1
      show(uploads.filter((other) => other.id !== id))
    } else change(id, { error: result.error })
  }
  window.removeEventListener('beforeunload', warn)
  sending = false
  return sent
}

export const dismissUpload = (id: number) => show(uploads.filter((entry) => entry.id !== id))

export function useUploads(): readonly Upload[] {
  return useSyncExternalStore((listener) => { listeners.add(listener); return () => { listeners.delete(listener) } }, () => uploads)
}
