import type { SVGProps } from 'react'

type P = SVGProps<SVGSVGElement>

const base = (props: P) => ({
  viewBox: '0 0 24 24',
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: 1.75,
  strokeLinecap: 'round' as const,
  strokeLinejoin: 'round' as const,
  'aria-hidden': true,
  focusable: false,
  width: '1em',
  height: '1em',
  ...props,
})

const drawn = (...paths: string[]) => (props: P) => <svg {...base(props)}>{paths.map((d) => <path key={d} d={d} />)}</svg>

export const LampIcon = drawn('M8.6 4.5h6.8l2.6 7H6l2.6-7Z', 'M12 11.5v8M8.5 19.5h7M15.2 11.5v2.6')
export const CandleIcon = drawn('M12 3.2c1.7 1.9 2.2 2.9 2.2 3.9a2.2 2.2 0 0 1-4.4 0c0-1 .5-2 2.2-3.9Z', 'M9.5 12h5v7.5h-5zM6.5 19.5h11M12 9.4V12')
export const OilIcon = drawn('M9.6 13.5C8 11.8 8.3 9.7 9.7 8.2V4.5h4.6v3.7c1.4 1.5 1.7 3.6.1 5.3', 'M7.5 13.5h9l-1 4h-7zM8 20.5h8M12 17.5v3')
export const FireIcon = drawn('M12 3.5c.6 3 4.8 5 4.8 9.5a4.8 4.8 0 0 1-9.6 0c0-1.7.8-2.9 1.9-3.9.2 1.3.7 2 1.5 2.4C10.3 8.7 10.5 6 12 3.5Z', 'M5 20.5h14')
export const SunIcon = drawn('M12 8.2a3.8 3.8 0 1 0 0 7.6 3.8 3.8 0 0 0 0-7.6Z', 'M12 3v1.8M12 19.2V21M3 12h1.8M19.2 12H21M5.7 5.7 7 7M17 17l1.3 1.3M5.7 18.3 7 17M17 7l1.3-1.3')
export const RainIcon = drawn('M7.3 14.5a3.8 3.8 0 0 1 .3-7.5 5 5 0 0 1 9.5 1.3 3.2 3.2 0 0 1-.4 6.2', 'M9 17.5l-.8 2.5M12.5 15.5l-1.3 4.5M16 17.5l-.8 2.5')
export const DayIcon = drawn('M5 4.5h14v15H5zM12 4.5v15M5 12h14')
export const WallIcon = drawn('M4.5 5.5h15v13h-15z')
export const UpIcon = drawn('m7 14 5-5 5 5')
export const DownIcon = drawn('m7 10 5 5 5-5')
export const DimIcon = drawn('M12 9.4a2.6 2.6 0 1 0 0 5.2 2.6 2.6 0 0 0 0-5.2Z', 'M12 5.6v.1M12 18.3v.1M5.6 12h.1M18.3 12h.1M7.5 7.5l.1.1M16.4 16.4l.1.1M7.5 16.5l.1-.1M16.4 7.6l.1-.1')
export const BrightIcon = SunIcon
export const StillIcon = drawn('M5 12h14')
export const LivelyIcon = drawn('M4 12c1.3-4.6 2.7-4.6 4 0s2.7 4.6 4 0 2.7-4.6 4 0 2.7 4.6 4 0')
export const ClockIcon = drawn('M12 3.4a8.6 8.6 0 1 0 0 17.2 8.6 8.6 0 0 0 0-17.2Z', 'M12 7.2V12l3.2 2')
export const MoonIcon = drawn('M19.4 14.2A8 8 0 0 1 9.8 4.6a8 8 0 1 0 9.6 9.6Z')
export const LeftIcon = drawn('M8.5 9h9.8v11H8.5zM5.6 3.2v1.4M2.9 5.9h1.4M3.6 3.9l1 1', 'M11.4 13h4M11.4 16h4')
export const RightIcon = drawn('M5.7 9h9.8v11H5.7zM18.4 3.2v1.4M21.1 5.9h-1.4M20.4 3.9l-1 1', 'M8.6 13h4M8.6 16h4')
