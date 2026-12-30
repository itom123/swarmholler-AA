import type { ReactNode } from 'react'
import { GlassDialog, GlassDialogClose, GlassDialogContent, GlassDialogDescription, GlassDialogFooter, GlassDialogTitle } from '@/components/liquid-glass/glass-dialog'
import { T } from '@/library/copy'

type Props = {
  title: ReactNode
  text?: ReactNode
  confirm: string
  onConfirm: () => unknown
  onClose: () => void
  disabled?: boolean
  form?: boolean
  back?: string
  children?: ReactNode
}

export function ConfirmDialog({ title, text, confirm, onConfirm, onClose, disabled, form = false, back, children }: Props) {
  return (
    <GlassDialog alert={!form} open onOpenChange={(open: boolean) => !open && onClose()}>
      <GlassDialogContent finalFocus={back}>
        <GlassDialogTitle>{title}</GlassDialogTitle>
        {text && <GlassDialogDescription>{text}</GlassDialogDescription>}
        {children}
        <GlassDialogFooter>
          <GlassDialogClose>{T.cancel}</GlassDialogClose>
          <GlassDialogClose variant="solid" className="dialog-main" disabled={disabled} action={async () => { await onConfirm() }}>{confirm}</GlassDialogClose>
        </GlassDialogFooter>
      </GlassDialogContent>
    </GlassDialog>
  )
}
