const MONTHS = ['JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC']
const NONE = '—'

const two = (n: number) => String(n).padStart(2, '0')
const usable = (at: number | null | undefined): at is number => typeof at === 'number' && Number.isFinite(at) && at > 0
const day = (d: Date) => `${two(d.getDate())}${MONTHS[d.getMonth()]}`
const year = (d: Date) => two(d.getFullYear() % 100)

const longForm = new Intl.DateTimeFormat('en-GB', {
  day: 'numeric', month: 'long', year: 'numeric', hour: '2-digit', minute: '2-digit', timeZoneName: 'short',
})

export function stamp(at: number | null | undefined, now = Date.now()): string {
  if (!usable(at)) return NONE
  const d = new Date(at)
  return d.getFullYear() === new Date(now).getFullYear() ? `${day(d)} ${two(d.getHours())}:${two(d.getMinutes())}` : `${day(d)}${year(d)}`
}

export function soonStamp(at: number | null | undefined, now = Date.now()): string {
  const soon = usable(at) && at - now < 24 * 60 * 60 * 1000
  return soon ? stamp(at, now).slice(-5) : stamp(at, now)
}

export function dayStamp(at: number | null | undefined): string {
  if (!usable(at)) return NONE
  const d = new Date(at)
  return `${day(d)}${year(d)}`
}

export function monthStamp(at: number | null | undefined): string {
  if (!usable(at)) return NONE
  const d = new Date(at)
  return `${MONTHS[d.getMonth()]}${year(d)}`
}

export function fullStamp(at: number | null | undefined): string {
  return usable(at) ? longForm.format(at) : NONE
}

export function ageStamp(milliseconds: number): string {
  const minutes = Math.floor(milliseconds / 60000)
  if (!(minutes >= 1)) return 'now'
  if (minutes < 60) return `${minutes}m`
  const hours = Math.floor(minutes / 60)
  return hours < 48 ? `${hours}h` : `${Math.floor(hours / 24)}d`
}
