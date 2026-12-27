import { useState } from 'react'
import { SHELF } from '@/copy/shelf'
import { arrangeShelves, moveToShelf } from '@/library/shelf'
import { tidyName, type ShelfName } from '@/library/shelf-list'
import { ConfirmDialog } from '@/ui/ConfirmDialog'
import { GlassField } from '@/ui/GlassField'
import { CheckIcon, ClearIcon } from '@/ui/icons'
import { DownIcon, UpIcon } from './icons'

const NEW = 'new'

function NewShelf({ value, onChange, onFocus }: { value: string; onChange: (value: string) => void; onFocus?: () => void }) {
  return <GlassField size="lg" name="new-shelf" aria-label={SHELF.newShelf} placeholder={SHELF.newShelf} autoComplete="off" value={value} onValueChange={onChange} onFocus={onFocus} clearable={false} className="w-full" />
}

export function MoveDialog({ names, from, shelves, onClose, onMoved }: { names: readonly string[]; from: string | null; shelves: readonly ShelfName[]; onClose: () => void; onMoved?: () => void }) {
  const [to, setTo] = useState<string | null>(shelves.length ? from : NEW)
  const [name, setName] = useState('')
  const isNew = to === NEW
  const move = async () => {
    const made = isNew ? (await arrangeShelves([...shelves, { name: tidyName(name) }]))?.at(-1) : to
    if (made === undefined) return
    await moveToShelf(names, made)
    onMoved?.()
  }
  return (
    <ConfirmDialog form title={SHELF.move} confirm={SHELF.move} disabled={isNew && !tidyName(name)} onConfirm={move} onClose={onClose}>
      {shelves.length > 0 && (
        <div className="shelf-choice" role="radiogroup" aria-label={SHELF.shelf}>
          {[{ id: null, name: SHELF.noShelf }, ...shelves].map((shelf) => (
            <label key={shelf.id ?? ''} className="shelf-choice__row">
              <input type="radio" name="shelf" checked={to === shelf.id} onChange={() => { setTo(shelf.id); setName('') }} />
              <span>{shelf.name}</span>
              <CheckIcon />
            </label>
          ))}
        </div>
      )}
      <NewShelf value={name} onChange={(next) => { setName(next); setTo(next || !shelves.length ? NEW : from) }} />
    </ConfirmDialog>
  )
}

type Row = Partial<ShelfName> & { name: string; key: string }

export function ShelvesDialog({ shelves, onClose }: { shelves: readonly ShelfName[]; onClose: () => void }) {
  const [rows, setRows] = useState<Row[]>(() => shelves.map((shelf) => ({ ...shelf, key: shelf.id })))
  const [name, setName] = useState('')
  const swap = (at: number, by: number) => setRows((list) => list.map((row, k) => (k === at ? list[at + by] : k === at + by ? list[at] : row)))
  const wanted = [...rows, ...(tidyName(name) ? [{ name, id: undefined }] : [])].map(({ id, name }) => ({ id, name: tidyName(name) }))
  const isSame = JSON.stringify(wanted) === JSON.stringify(shelves.map(({ id, name }) => ({ id, name })))
  return (
    <ConfirmDialog form title={SHELF.shelves} confirm={SHELF.save} disabled={isSame || wanted.some((shelf) => !shelf.name)} onConfirm={() => arrangeShelves(wanted)} onClose={onClose}>
      {rows.length > 0 && (
        <ul className="shelf-rows">
          {rows.map((row, at) => (
            <li key={row.key}>
              <GlassField size="md" name={`shelf-${row.key}`} aria-label={SHELF.shelfName(at + 1)} autoComplete="off" value={row.name} onValueChange={(next: string) => setRows((list) => list.map((other) => (other === row ? { ...row, name: next } : other)))} clearable={false} className="w-full" />
              <button type="button" className="shelf-rows__act" aria-label={SHELF.up(row.name)} disabled={at === 0} onClick={() => swap(at, -1)}><UpIcon /></button>
              <button type="button" className="shelf-rows__act" aria-label={SHELF.down(row.name)} disabled={at === rows.length - 1} onClick={() => swap(at, 1)}><DownIcon /></button>
              <button type="button" className="shelf-rows__act" aria-label={SHELF.drop(row.name)} onClick={() => setRows((list) => list.filter((other) => other !== row))}><ClearIcon /></button>
            </li>
          ))}
        </ul>
      )}
      <NewShelf value={name} onChange={setName} />
    </ConfirmDialog>
  )
}
