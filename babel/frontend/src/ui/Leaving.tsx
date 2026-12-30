import { READER } from '@/copy/reader'
import { copyWithToast } from '@/library/clipboard'
import { goOutside } from '@/library/reader'
import { ConfirmDialog } from './ConfirmDialog'
import { CopyIcon } from './icons'

const readable = (text: string) => { try { return decodeURI(text) } catch { return text } }

function partsOf({ protocol, host, href, pathname }: URL) {
  if (protocol === 'mailto:') return { before: '', place: readable(pathname), after: '' }
  const start = href.indexOf(host)
  const after = href.slice(start + host.length)
  return { before: href.slice(0, start), place: host, after: after === '/' ? '' : readable(after) }
}

export function Leaving({ address, onClose }: { address: URL; onClose: () => void }) {
  const isMail = address.protocol === 'mailto:'
  const { before, place, after } = partsOf(address)
  const plain = isMail ? place : address.href
  return (
    <ConfirmDialog title={isMail ? READER.write : READER.leave} confirm={isMail ? READER.mail : READER.visit} onConfirm={() => goOutside(address)} onClose={onClose}>
      <div className="leaving">
        <p className="leaving__address" tabIndex={0}>{before}<b>{place}</b>{after}</p>
        <button type="button" className="leaving__copy" aria-label={READER.copyAddress} title={READER.copyAddress} onClick={() => void copyWithToast(plain, READER.copied)}><CopyIcon /></button>
      </div>
    </ConfirmDialog>
  )
}
