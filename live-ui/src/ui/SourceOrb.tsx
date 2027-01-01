import { useId, type ComponentType, type SVGProps } from 'react'

export type SourceTone = 'local' | 'notes' | 'github' | 'zlib' | 'copies' | 'index' | 'deep' | 'proquest'
export type SourceIcon = ComponentType<SVGProps<SVGSVGElement>>

const PAINT: Record<Exclude<SourceTone, 'deep' | 'proquest'>, readonly [string, string, string]> = {
  local: ['#4fd887', '#1e9e4a', '#157a38'],
  notes: ['#ffd166', '#f59e0b', '#c26a00'],
  github: ['#b79bff', '#7d4df0', '#5b2fc4'],
  zlib: ['#5cc2ff', '#0a84ff', '#0866e0'],
  copies: ['#ff94c2', '#db3a86', '#a3195c'],
  index: ['#9a9aa1', '#6b6b72', '#4c4c52'],
}

const LIGHTS = [
  { at: [4.5, 5], reach: 12, hue: '#7c5cff' },
  { at: [20.5, 6], reach: 10.5, hue: '#ffb52e' },
  { at: [19.5, 19], reach: 11.5, hue: '#ff3fa4' },
  { at: [4.5, 18.5], reach: 11.5, hue: '#12c8ff' },
] as const

export function SourceOrb({ tone, icon: Icon }: { tone: SourceTone; icon: SourceIcon }) {
  const paint = `orb-${useId().replace(/\W/g, '')}`
  if (tone === 'deep') return <GlowingOrb paint={paint} icon={Icon} />
  if (tone === 'proquest') return <WhiteOrb paint={paint} icon={Icon} />
  const [light, body, shade] = PAINT[tone]
  return (
    <svg className="orb" viewBox="0 0 24 24" fill="none" aria-hidden focusable={false}>
      <linearGradient id={paint} x1="0.2" y1="0" x2="0.8" y2="1">
        <stop stopColor={light} />
        <stop offset="0.55" stopColor={body} />
        <stop offset="1" stopColor={shade} />
      </linearGradient>
      <circle cx="12" cy="12" r="12" fill={`url(#${paint})`} />
      <circle cx="12" cy="12" r="11.5" stroke="#fff" strokeOpacity="0.5" />
      <Icon x={5} y={5} width={14} height={14} stroke="#fff" strokeWidth={2.1} />
    </svg>
  )
}

function GlowingOrb({ paint, icon: Icon }: { paint: string; icon: SourceIcon }) {
  return (
    <svg className="orb orb--deep" viewBox="0 0 24 24" fill="none" aria-hidden focusable={false}>
      {LIGHTS.map(({ at: [cx, cy], reach, hue }, i) => (
        <radialGradient key={hue} id={`${paint}-${i}`} gradientUnits="userSpaceOnUse" cx={cx} cy={cy} r={reach}>
          <stop stopColor={hue} />
          <stop offset="0.45" stopColor={hue} stopOpacity="0.62" />
          <stop offset="1" stopColor={hue} stopOpacity="0" />
        </radialGradient>
      ))}
      <radialGradient id={`${paint}-core`} gradientUnits="userSpaceOnUse" cx="12" cy="11.5" r="9.5">
        <stop stopColor="#fff" />
        <stop offset="0.5" stopColor="#fff" stopOpacity="0.9" />
        <stop offset="1" stopColor="#fff" stopOpacity="0" />
      </radialGradient>
      <linearGradient id={`${paint}-shine`}>
        <stop stopColor="#fff" stopOpacity="0" />
        <stop offset="0.5" stopColor="#fff" stopOpacity="0.95" />
        <stop offset="1" stopColor="#fff" stopOpacity="0" />
      </linearGradient>
      <clipPath id={`${paint}-ball`}><circle cx="12" cy="12" r="12" /></clipPath>
      <circle cx="12" cy="12" r="12" fill="#f3eeff" />
      {LIGHTS.map(({ hue }, i) => <circle key={hue} cx="12" cy="12" r="12" fill={`url(#${paint}-${i})`} />)}
      <circle cx="12" cy="12" r="12" fill={`url(#${paint}-core)`} />
      <g clipPath={`url(#${paint}-ball)`}>
        <rect className="orb__shine" x="-16" y="-6" width="10" height="36" fill={`url(#${paint}-shine)`} />
      </g>
      <circle cx="12" cy="12" r="11.4" stroke="#fff" strokeOpacity="0.85" strokeWidth="1.2" />
      <Icon x={5} y={5} width={14} height={14} stroke="#33235f" strokeWidth={2.2} />
    </svg>
  )
}

function WhiteOrb({ paint, icon: Icon }: { paint: string; icon: SourceIcon }) {
  return (
    <svg className="orb orb--proquest" viewBox="0 0 24 24" fill="none" aria-hidden focusable={false}>
      <radialGradient id={`${paint}-pearl`} gradientUnits="userSpaceOnUse" cx="12" cy="10.5" r="13.5">
        <stop stopColor="#fff" />
        <stop offset="0.58" stopColor="#fff" />
        <stop offset="0.84" stopColor="#efefef" />
        <stop offset="1" stopColor="#c2c2c2" />
      </radialGradient>
      <circle cx="12" cy="12" r="12" fill={`url(#${paint}-pearl)`} />
      <circle cx="12" cy="12" r="11.75" stroke="#000" strokeOpacity="0.2" strokeWidth="0.5" />
      <circle cx="12" cy="12" r="11" stroke="#fff" strokeOpacity="0.9" />
      <Icon x={5} y={5} width={14} height={14} stroke="#1f1f1f" strokeWidth={2.2} />
    </svg>
  )
}
