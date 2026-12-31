export type Reply = { status: number; data: any }
export type Carry = (method: string, path: string, body: Blob | object, onSent?: (bytes: number) => void) => Promise<Reply>
type Wishes = { kind: string; filename: string; visibility: string; title?: string }

const ROOT = '/api/v2/items/uploads'
export const PAUSES_MS = [1000, 2000, 4000, 8000, 15000, 30000, 30000, 30000]
const wait = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms))
const canPass = (status: number) => status === 0 || status === 408 || status === 429 || status >= 500

async function insist(ask: () => Promise<Reply>, pause: (ms: number) => Promise<void>): Promise<Reply> {
  for (const ms of PAUSES_MS) {
    const reply = await ask()
    if (!canPass(reply.status)) return reply
    await pause(ms)
  }
  return ask()
}

export async function sendInPieces(file: Blob, wishes: Wishes, carry: Carry, onShare: (share: number) => void = () => {}, pause = wait): Promise<Reply> {
  const begun = await insist(() => carry('POST', ROOT, { ...wishes, size: file.size }), pause)
  if (begun.status !== 201) return begun
  const { id, piece } = begun.data
  let received = 0
  while (received < file.size) {
    const at = received
    const reply = await insist(() => carry('PUT', `${ROOT}/${id}?at=${at}`, file.slice(at, at + piece), (sent) => onShare(Math.min(at + sent, file.size) / file.size)), pause)
    if (reply.status !== 200) return reply
    received = reply.data.received
    onShare(received / file.size)
  }
  return insist(() => carry('POST', `${ROOT}/${id}/finish`, {}), pause)
}
