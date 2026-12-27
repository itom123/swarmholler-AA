import { nameIt } from '../js/icons.js'

const AWAKE_MS = 4 * 60_000
const WISH = 'library.full'
const icon = (path) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${path}"/></svg>`
const OPEN = icon('M14.5 4.5h5v5M19.2 4.8 13.6 10.4M9.5 19.5h-5v-5M4.8 19.2l5.6-5.6')
const SHUT = icon('M19 10h-5V5M14.3 9.7l5.2-5.2M5 14h5v5M9.7 14.3l-5.2 5.2')

export function fillTheScreen() {
  const { document: page } = window.parent
  if (!page.fullscreenEnabled) return
  const button = Object.assign(document.createElement('button'), { type: 'button', className: 'ib', id: 'rb-full' })
  button.dataset.ours = ''
  document.getElementById('light-btn').after(button)
  const show = () => {
    const isFull = !!page.fullscreenElement
    document.body.toggleAttribute('data-full', isFull)
    button.innerHTML = isFull ? SHUT : OPEN
    nameIt(button, isFull ? 'Leave full screen' : 'Full screen')
  }
  button.addEventListener('click', () => {
    const isFull = !!page.fullscreenElement
    localStorage.setItem(WISH, isFull ? 'off' : 'on')
    void (isFull ? page.exitFullscreen() : page.documentElement.requestFullscreen({ navigationUI: 'hide' })).catch(() => {})
  })
  page.addEventListener('fullscreenchange', show)
  show()
}

export function stayAwake({ reader }) {
  if (!navigator.wakeLock || !matchMedia('(pointer: coarse)').matches) return { rest() {} }
  let lock = null
  let timer = 0
  const rest = () => {
    clearTimeout(timer)
    void lock?.release().catch(() => {})
    lock = null
  }
  async function wake() {
    if (!reader.isOpen || document.hidden) return
    clearTimeout(timer)
    timer = setTimeout(rest, AWAKE_MS)
    if (lock && !lock.released) return
    lock = await navigator.wakeLock.request('screen').catch(() => null)
  }
  document.addEventListener('pointerdown', () => void wake(), { passive: true, capture: true })
  return { rest }
}
