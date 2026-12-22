/**
 * CSRF header for unsafe requests to the library host's legacy routes (/api/jobs, /archive, /api/live).
 * The server sets the readable babel_csrf cookie at sign-in and compares it with this header.
 */
export function csrfHeader(): Record<string, string> {
  if (typeof document === 'undefined') return {}
  const m = document.cookie.match(/(?:^|; )babel_csrf=([^;]*)/)
  return m ? { 'X-CSRF-Token': decodeURIComponent(m[1]) } : {}
}
