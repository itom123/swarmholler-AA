import { useEffect, useRef, useState, type ReactNode } from 'react'
import { GlassButton, type GlassButtonProps } from '@/components/liquid-glass'

type State = 'idle' | 'pending' | 'success' | 'failed'

type Props = {
  children: ReactNode
  onAction: () => unknown
  pendingLabel: ReactNode
  successLabel: ReactNode
  errorLabel: ReactNode
  icon?: ReactNode
  brief?: boolean
  resetKey?: unknown
} & Omit<GlassButtonProps, 'children' | 'icon' | 'iconPosition' | 'onClick' | 'asChild' | 'pendingAnnouncement'>

const STATES: readonly State[] = ['idle', 'pending', 'success', 'failed']
const line = { viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', strokeWidth: 2.5, strokeLinecap: 'round', strokeLinejoin: 'round', 'aria-hidden': true } as const
export const SPINNER = <svg {...line} data-glass-spin=""><path d="M20.5 12a8.5 8.5 0 1 1-5.87-8.08" /></svg>
const CHECK = <svg {...line}><path data-glass-draw="" d="m4.5 12.5 5 5 10-11" /></svg>

export function ActionButton({ children, onAction, pendingLabel, successLabel, errorLabel, icon, brief = false, resetKey, size = 'lg', className = '', ...rest }: Props) {
  const [state, setState] = useState<State>('idle')
  const run = useRef(0)
  const release = useRef<() => void>(undefined)
  const lastKey = useRef(resetKey)

  useEffect(() => () => { run.current = -1 }, [])
  useEffect(() => {
    if (Object.is(lastKey.current, resetKey)) return
    lastKey.current = resetKey
    run.current += 1
    release.current?.()
    setState('idle')
  }, [resetKey])

  const press = () => new Promise<void>((done) => {
    if (state === 'pending' || state === 'success') return done()
    release.current = done
    run.current += 1
    const mine = run.current
    const end = (next: State) => {
      if (mine === run.current) setState(next)
      done()
    }
    setState('pending')
    new Promise((ready) => ready(onAction())).then(() => end('success'), () => end('failed'))
  })

  const words: Record<State, ReactNode> = { idle: children, pending: pendingLabel, success: successLabel, failed: errorLabel }
  const signs: Record<State, ReactNode> = { idle: icon, pending: SPINNER, success: brief ? null : CHECK, failed: icon }
  const face = (of: State) => (
    <>
      {signs[of]}
      {!(brief && of === 'pending') && <span>{words[of]}</span>}
    </>
  )

  return (
    <GlassButton size={size} className={`action ${className}`} data-state={state} aria-disabled={state === 'pending' || state === 'success' || undefined} pendingAnnouncement="" onClick={press} {...rest}>
      <span className="action__faces">
        {STATES.map((of) => <span key={of} aria-hidden className="action__face" data-room="">{face(of)}</span>)}
        <span key={`now-${state}`} aria-hidden className="action__face">{face(state)}</span>
        <span key="name" className="visually-hidden">{children}</span>
        <span key="said" role="status" className="visually-hidden">{state === 'idle' ? '' : words[state]}</span>
      </span>
    </GlassButton>
  )
}
