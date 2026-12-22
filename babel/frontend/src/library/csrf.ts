export function csrfHeader(): Record<string, string> {
  if (typeof document === 'undefined') return {}
  const m = document.cookie.match(/(?:^|; )babel_csrf=([^;]*)/)
  return m ? { 'X-CSRF-Token': decodeURIComponent(m[1]) } : {}
}
