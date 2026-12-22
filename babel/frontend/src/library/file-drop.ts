import { useEffect, useRef, useState } from 'react'

let targets = 0
let installed = false

const carriesFiles = (event: DragEvent) => Array.from(event.dataTransfer?.types ?? []).includes('Files')

export function installDropGuard(): void {
  if (installed || typeof window === 'undefined') return
  installed = true
  window.addEventListener('dragover', (event) => {
    if (!carriesFiles(event)) return
    event.preventDefault()
    if (targets === 0 && event.dataTransfer) event.dataTransfer.dropEffect = 'none'
  })
  window.addEventListener('drop', (event) => {
    if (carriesFiles(event)) event.preventDefault()
  })
}

export function useFileDrop(enabled: boolean, onFiles: (files: File[]) => void): boolean {
  const [active, setActive] = useState(false)
  const handler = useRef(onFiles)
  handler.current = onFiles

  useEffect(() => {
    if (!enabled) { setActive(false); return }
    targets += 1
    let depth = 0
    const enter = (event: DragEvent) => { if (!carriesFiles(event)) return; event.preventDefault(); depth += 1; setActive(true) }
    const over = (event: DragEvent) => { if (!carriesFiles(event)) return; event.preventDefault(); if (event.dataTransfer) event.dataTransfer.dropEffect = 'copy' }
    const leave = (event: DragEvent) => { if (!carriesFiles(event)) return; depth = Math.max(0, depth - 1); if (depth === 0) setActive(false) }
    const drop = (event: DragEvent) => {
      if (!carriesFiles(event)) return
      event.preventDefault()
      depth = 0
      setActive(false)
      const files = Array.from(event.dataTransfer?.files ?? [])
      if (files.length) handler.current(files)
    }
    const end = () => { depth = 0; setActive(false) }
    window.addEventListener('dragenter', enter)
    window.addEventListener('dragover', over)
    window.addEventListener('dragleave', leave)
    window.addEventListener('drop', drop)
    window.addEventListener('dragend', end)
    return () => {
      targets -= 1
      window.removeEventListener('dragenter', enter)
      window.removeEventListener('dragover', over)
      window.removeEventListener('dragleave', leave)
      window.removeEventListener('drop', drop)
      window.removeEventListener('dragend', end)
    }
  }, [enabled])

  return active
}
