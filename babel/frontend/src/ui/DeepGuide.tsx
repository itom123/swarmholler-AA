import { useRef, useState, type SVGProps } from 'react'
import { GlassDialog, GlassDialogClose, GlassDialogContent, GlassDialogDescription, GlassDialogFooter, GlassDialogTitle } from '@/components/liquid-glass/glass-dialog'
import { GUIDE } from '@/copy/guide'
import { moneyLeft } from '@/library/money'
import { soonStamp } from '@/library/time'
import { actions, type DeepBudget } from '@/proto/store'
import { IndexIcon } from './icons'
import { LensTabs, type LensTab } from './LensTabs'
import { SourceOrb } from './SourceOrb'
import './deep-guide.css'

const STEPS = ['on', 'deep', 'off', 'budget'] as const
type Step = (typeof STEPS)[number]
type Spot = readonly [x: number, y: number]

const SPOTS: Record<Step, { wide: Spot; narrow: Spot }> = {
  on: { wide: [88.3, 9.8], narrow: [83.5, 26.9] },
  deep: { wide: [88.3, 9.8], narrow: [83.5, 26.9] },
  off: { wide: [88.3, 9.8], narrow: [83.5, 26.9] },
  budget: { wide: [50, 71.2], narrow: [50, 63.5] },
}

const DollarIcon = (props: SVGProps<SVGSVGElement>) => (
  <svg viewBox="0 0 24 24" fill="none" strokeLinecap="round" strokeLinejoin="round" {...props}>
    <path d="M16.5 8c-.6-1.7-2.2-2.7-4.5-2.7-2.6 0-4.4 1.2-4.4 3.2 0 4.6 9.2 2.2 9.2 6.9 0 2-1.9 3.3-4.8 3.3-2.5 0-4.3-1.1-4.9-3M12 2.8v18.4" />
  </svg>
)

const OffOrb = () => (
  <svg className="orb" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeLinecap="round" aria-hidden focusable={false}>
    <circle cx="12" cy="12" r="11.4" strokeDasharray="2.6 2.37" strokeOpacity="0.55" />
    <path d="M12 8v8M8 12h8" strokeWidth="1.5" />
  </svg>
)

const TABS: readonly LensTab<Step>[] = [
  { value: 'on', label: GUIDE.on.tab, icon: <SourceOrb tone="index" icon={IndexIcon} /> },
  { value: 'deep', label: GUIDE.deep.tab, icon: <SourceOrb tone="deep" icon={IndexIcon} /> },
  { value: 'off', label: GUIDE.off.tab, icon: <OffOrb /> },
  { value: 'budget', label: GUIDE.budget.tab, icon: <SourceOrb tone="notes" icon={DollarIcon} /> },
]

const pictureOf = (step: Step, shape: 'wide' | 'narrow') => `/guide/deep-index-${step}-${shape}-${document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light'}.webp`
const at = ([x, y]: Spot, name: string) => ({ [`--${name}-x`]: `${x}%`, [`--${name}-y`]: `${y}%` })

export function DeepGuide({ budget }: { budget: DeepBudget }) {
  const [open, setOpen] = useState(true)
  const [step, setStep] = useState<Step>('on')
  const turns = useRef(false)
  const told = useRef<HTMLDivElement>(null)
  const place = STEPS.indexOf(step)
  const isLast = place === STEPS.length - 1
  const words = GUIDE[step]
  const forward = () => {
    if (isLast) return
    turns.current = true
    setStep(STEPS[place + 1])
  }
  const onOpenChange = (next: boolean) => {
    const turned = turns.current
    turns.current = false
    if (next || turned) return
    setOpen(false)
    void actions.deepIndexTaught()
  }
  return (
    <GlassDialog open={open} onOpenChange={onOpenChange}>
      <GlassDialogContent className="guide" tint={0.82} initialFocus={() => told.current}>
        <div className="guide__steps"><LensTabs tabs={TABS} value={step} onSelect={setStep} label={GUIDE.steps} className="lens-tabs--orbs" /></div>
        <div className="guide__stage">
          {STEPS.map((each) => (
            <picture key={each} className="guide__shot" data-shown={each === step}>
              <source media="(max-width: 639px)" srcSet={pictureOf(each, 'narrow')} />
              <img src={pictureOf(each, 'wide')} alt="" draggable={false} />
            </picture>
          ))}
          <span key={step} className="guide__spot" data-step={step} style={{ ...at(SPOTS[step].wide, 'wide'), ...at(SPOTS[step].narrow, 'narrow') }} aria-hidden />
        </div>
        <div ref={told} className="guide__words" tabIndex={-1} aria-live="polite">
          <GlassDialogTitle>{words.title.replace('{limit}', moneyLeft(budget.limit))}</GlassDialogTitle>
          <GlassDialogDescription className="guide__text">{words.text.replace('{time}', soonStamp(budget.resetAt))}</GlassDialogDescription>
        </div>
        <GlassDialogFooter>
          <GlassDialogClose variant="solid" className="dialog-main" onClick={forward}>{isLast ? GUIDE.done : GUIDE.next}</GlassDialogClose>
        </GlassDialogFooter>
      </GlassDialogContent>
    </GlassDialog>
  )
}
