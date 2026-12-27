import { GlassLayer, GlassTabs, type GlassTabsProps } from '@/components/liquid-glass'

export function GlassStrip<T extends string>({ className = '', ...tabs }: GlassTabsProps<T>) {
  return (
    <div className={`glass-strip ${className}`} data-glass-host="">
      <GlassLayer swell={false} />
      <GlassTabs {...tabs} className="bg-transparent" />
    </div>
  )
}
