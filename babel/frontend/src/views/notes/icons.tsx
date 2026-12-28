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

export const NotebookIcon = drawn('M7.5 3.5h9a2 2 0 0 1 2 2v13a2 2 0 0 1-2 2h-9z', 'M5 7.5h4M5 12h4M5 16.5h4', 'M12 8.5h3.5M12 12h3.5')
export const TabletIcon = drawn('M7 3.5h10a1.5 1.5 0 0 1 1.5 1.5v14a1.5 1.5 0 0 1-1.5 1.5H7A1.5 1.5 0 0 1 5.5 19V5A1.5 1.5 0 0 1 7 3.5Z', 'M8.5 3.5v17M11.5 8h4M11.5 11.5h4M11.5 15h2.5')
export const PenIcon = drawn('m14.5 5.5 4 4L8 20H4v-4z', 'm12.5 7.5 4 4')
export const MarkerIcon = drawn('m13.5 4.5 6 6-6.5 6.5h-4l-2-2v-4z', 'm9 9 6 6M4 20.5h16')
export const TypeIcon = drawn('M5.5 7.5v-2h13v2', 'M12 5.5v13', 'M9.5 18.5h5')
export const ScribbleIcon = drawn('M4 14.5c1.8-5 4.2-7 5-5.6.9 1.500-2.300 6.400-.7 6.800 1.700.4 3-5.700 4.900-5.500 1.500.2-.3 4.700 1.300 5 1.300.3 2.200-2.600 5.500-3.200')
