export function followPress(at: HTMLElement): { answered(): void; end(): void } {
  let isClickDue = false
  const begin = () => { isClickDue = false }
  const swallow = (event: MouseEvent) => {
    if (!isClickDue || !event.isTrusted || !event.detail || !at.contains(event.target as Node)) return
    isClickDue = false
    event.preventDefault()
    event.stopImmediatePropagation()
  }
  at.addEventListener('pointerdown', begin)
  addEventListener('click', swallow, true)
  return {
    answered() { isClickDue = true },
    end() {
      at.removeEventListener('pointerdown', begin)
      removeEventListener('click', swallow, true)
    },
  }
}
