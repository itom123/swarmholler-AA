const PRESS = [' ', 'Enter']
const CONTROL = ':is(a, button, select, summary):focus-visible'
const canTellOpen = CSS.supports('selector(:open)')

const isPress = ({ key, target }) => PRESS.includes(key) && target.matches(CONTROL)
const closesPicker = ({ key, target }) => key === 'Escape' && canTellOpen && target.closest('select')?.matches(':open')

export function keepKeys() {
  document.body.addEventListener('keydown', (event) => { if (isPress(event) || closesPicker(event)) event.stopPropagation() })
}
