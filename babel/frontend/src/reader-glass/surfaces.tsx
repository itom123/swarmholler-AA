import { memo, useLayoutEffect } from 'react'
import { createPortal } from 'react-dom'
import { GlassLayer } from '@/components/liquid-glass/glass-layer'

const FLASH = 0.5
const kept = new Map<HTMLElement, Element[]>()

export function keep() {
  for (const [host, drawn] of kept) for (const each of drawn) if (each.parentNode !== host) host.append(each)
}

function useHost(at: HTMLElement) {
  useLayoutEffect(() => {
    at.dataset.glassHost = ''
    kept.set(at, [...at.children].filter((child) => child instanceof HTMLCanvasElement && child.style.zIndex))
    return () => {
      kept.delete(at)
      delete at.dataset.glassHost
    }
  }, [at])
}

export const Bar = memo(function Bar({ at, isButton }: { at: HTMLElement; isButton: boolean }) {
  useHost(at)
  return createPortal(<GlassLayer swell={isButton} flash={isButton ? 0 : FLASH} />, at)
})

export const Button = memo(function Button({ at }: { at: HTMLElement }) {
  useHost(at)
  return createPortal(<GlassLayer material="tinted" />, at)
})
