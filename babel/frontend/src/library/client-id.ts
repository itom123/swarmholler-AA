const CLIENT_KEY = 'swarmholler.client'

function newClientId(): string {
  const bytes = new Uint8Array(16)
  if (typeof crypto !== 'undefined' && typeof crypto.getRandomValues === 'function') crypto.getRandomValues(bytes)
  else for (let i = 0; i < bytes.length; i++) bytes[i] = Math.floor(Math.random() * 256)
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('')
}

function readClientId(): string {
  try {
    const known = localStorage.getItem(CLIENT_KEY)
    if (known && /^[a-f0-9]{32}$/.test(known)) return known
    const id = newClientId()
    localStorage.setItem(CLIENT_KEY, id)
    return id
  } catch { return newClientId() }
}

export const CLIENT_ID = readClientId()
