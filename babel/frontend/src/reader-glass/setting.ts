const PARTS = ['bar', 'finder', 'tray', 'tray-mini', 'arrange-pop', 'light-pop', 'goto', 'picked', 'ink-pop', 'panel', 'flag-tip', 'toast']

const parts = () => PARTS.map((id) => document.getElementById(id)).filter((part) => part !== null)

export function shade() {
  const { tone, theme, night } = document.body.dataset
  const shown = tone ?? (theme === 'light' && night === undefined ? 'light' : 'dark')
  for (const part of parts()) {
    part.dataset.glassSkip = ''
    if (part.dataset.theme !== shown) part.dataset.theme = shown
  }
}
