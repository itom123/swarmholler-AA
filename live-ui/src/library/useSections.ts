import { useCallback, useEffect, useMemo, useState } from 'react'
import { readChoice, readCopiesMode, readDeep, saveChoice, saveCopiesMode, saveDeep, shownSections, turn, type Choice, type CopiesMode } from './section-filter'
import type { SectionId } from './section-spy'

const store = () => { try { return window.localStorage } catch { return undefined } }

export function useSections(present: readonly SectionId[]) {
  const [choice, setChoice] = useState<Choice>(() => readChoice(store()))
  useEffect(() => {
    const look = () => setChoice(readChoice(store()))
    window.addEventListener('storage', look)
    return () => window.removeEventListener('storage', look)
  }, [])
  const on = useMemo(() => new Set(shownSections(choice, present)), [choice, present])
  const toggle = useCallback((id: SectionId) => {
    const next = turn(choice, present, id)
    saveChoice(store(), next)
    setChoice(next)
  }, [choice, present])
  return { on, toggle }
}

export function useDeep() {
  const [deep, setDeep] = useState(() => readDeep(store()))
  useEffect(() => {
    const look = () => setDeep(readDeep(store()))
    window.addEventListener('storage', look)
    return () => window.removeEventListener('storage', look)
  }, [])
  const deepen = useCallback((next: boolean) => {
    saveDeep(store(), next)
    setDeep(next)
  }, [])
  return { deep, deepen }
}

export function useCopiesMode() {
  const [copiesMode, setCopiesModeState] = useState<CopiesMode>(() => readCopiesMode(store()))
  useEffect(() => {
    const look = () => setCopiesModeState(readCopiesMode(store()))
    window.addEventListener('storage', look)
    return () => window.removeEventListener('storage', look)
  }, [])
  const setCopiesMode = useCallback((next: CopiesMode) => {
    saveCopiesMode(store(), next)
    setCopiesModeState(next)
  }, [])
  return { copiesMode, setCopiesMode }
}
