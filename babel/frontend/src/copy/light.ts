import type { LightId } from '@/library/reader'

export const LIGHT = {
  title: 'Light',
  lamps: 'Lights',
  lamp: { candle: 'Candle', oil: 'Oil lamp', desk: 'Desk lamp', fire: 'Fireside', sun: 'Sunny window', rain: 'Rainy window' } satisfies Record<LightId, string>,
  brightness: { candle: 'Brightness', oil: 'Wick', desk: 'Dimmer', fire: 'Fire', sun: 'Sun', rain: 'Daylight' } satisfies Record<LightId, string>,
  liveliness: { candle: 'Flicker', oil: 'Flicker', desk: 'Flicker', fire: 'Flames', sun: 'Breeze', rain: 'Rain' } satisfies Record<LightId, string>,
  warmth: 'Warmth',
  time: 'Time of day',
  day: 'Daylight',
  clock: 'Follow the clock',
  side: 'Side',
  left: 'On the left',
  right: 'On the right',
  minutes: 'Minutes',
  more: '+5',
  moreLong: 'Five more minutes',
  dark: 'Dark pages',
  wall: 'Wall',
  walls: { light: 'Light wall', dark: 'Black wall' },
  now: (lamps: string[], left: number | null) => ['Light', lamps.join(', '), left !== null && `${Math.ceil(left / 60)} minutes left`].filter(Boolean).join(': '),
}
