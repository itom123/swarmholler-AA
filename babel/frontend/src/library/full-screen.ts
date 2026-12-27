const WISH = 'library.full'
const HANDHELD_PX = 600

const isHandheld = () => matchMedia('(pointer: coarse)').matches && Math.min(screen.width, screen.height) < HANDHELD_PX

export function fillScreen() {
  if (!document.fullscreenEnabled || document.fullscreenElement || !isHandheld() || localStorage.getItem(WISH) === 'off') return
  document.documentElement.requestFullscreen({ navigationUI: 'hide' }).catch(() => {})
}

export function leaveFullScreen() {
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {})
}
