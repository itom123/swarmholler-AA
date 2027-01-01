import { toast } from '@/app/toast'
import { T } from './copy'

export async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text)
      return true
    }
  } catch { }
  const area = document.createElement('textarea')
  area.value = text
  area.setAttribute('readonly', '')
  area.style.position = 'fixed'
  area.style.opacity = '0'
  const host = document.activeElement?.closest('[role="dialog"],[role="alertdialog"]') ?? document.body
  host.append(area)
  area.select()
  let copied = false
  try { copied = document.execCommand('copy') } catch { }
  area.remove()
  return copied
}

export async function copyLater(text: Promise<string>): Promise<boolean> {
  try {
    if (navigator.clipboard && 'ClipboardItem' in window && window.isSecureContext) {
      await navigator.clipboard.write([new ClipboardItem({ 'text/plain': text.then((words) => new Blob([words], { type: 'text/plain' })) })])
      return true
    }
  } catch { }
  return copyText(await text)
}

export async function copyWithToast(text: string, done: string) {
  if (await copyText(text)) toast.success(done)
  else toast.error(T.copyFailed)
}
