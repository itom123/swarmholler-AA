import { MenuItemIndicator, MenuRadioGroup, MenuRadioItem } from '@ui-sdk/react/menu'
import type { ComponentType, ReactNode } from 'react'
import { GlassDropdownMenu, GlassDropdownMenuContent, GlassDropdownMenuSeparator, GlassDropdownMenuTrigger } from '@/components/liquid-glass/glass-dropdown-menu'
import { SHELF } from '@/copy/shelf'
import type { Lamp, Room, Wall } from '@/library/room'
import { lightLamp, paintTheWall } from '@/library/shelf'
import { CheckIcon } from '@/ui/icons'
import { CandleIcon, DayIcon, FireIcon, LampIcon, OilIcon, RainIcon, SunIcon } from './icons'

type Choice = Lamp | 'none'

const LAMPS: [Choice, ComponentType][] = [['none', DayIcon], ['candle', CandleIcon], ['oil', OilIcon], ['desk', LampIcon], ['fire', FireIcon], ['sun', SunIcon], ['rain', RainIcon]]
const WALLS: readonly Wall[] = ['light', 'dark', 'color']

function Option({ value, icon, children }: { value: string; icon: ReactNode; children: ReactNode }) {
  return (
    <MenuRadioItem value={value} closeOnSelect className="light-menu__item">
      {icon}
      <span>{children}</span>
      <MenuItemIndicator className="light-menu__check"><CheckIcon /></MenuItemIndicator>
    </MenuRadioItem>
  )
}

export function LightMenu({ room, theme }: { room: Room | null; theme: Wall }) {
  const [lamp = 'none'] = room?.lamps ?? []
  return (
    <GlassDropdownMenu>
      <GlassDropdownMenuTrigger className="more light-menu" aria-label={`${SHELF.light}: ${SHELF.lamp[lamp]}`} title={SHELF.light} data-on={lamp !== 'none' || undefined}><LampIcon /></GlassDropdownMenuTrigger>
      <GlassDropdownMenuContent align="end" className="more-menu">
        <MenuRadioGroup aria-label={SHELF.light} value={lamp} onValueChange={(next: Choice) => void lightLamp(next === 'none' ? null : next)}>
          {LAMPS.map(([value, Icon]) => <Option key={value} value={value} icon={<Icon />}>{SHELF.lamp[value]}</Option>)}
        </MenuRadioGroup>
        <GlassDropdownMenuSeparator />
        <MenuRadioGroup aria-label={SHELF.wall.light} value={room?.paint ?? theme} onValueChange={(next: Wall) => void paintTheWall(next)}>
          {WALLS.map((value) => <Option key={value} value={value} icon={<i className="light-menu__wall" data-wall={value} />}>{SHELF.wall[value]}</Option>)}
        </MenuRadioGroup>
      </GlassDropdownMenuContent>
    </GlassDropdownMenu>
  )
}
