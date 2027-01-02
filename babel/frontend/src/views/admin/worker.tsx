import { useMemo } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { Checkbox } from '@/components/liquid-glass/controls/Checkbox'
import { navigate } from '@/app/router'
import { toast } from '@/app/toast'
import { AD } from '@/copy/admin'
import { FILES } from '@/copy/files'
import { countReasons, isStuck, reasonsOf, retryHelps } from '@/library/backlog'
import { trashItems, useSelection, type Selection } from '@/library/file-actions'
import { isBusy, WORKER_LOOK } from '@/library/worker-state'
import { actions, useStore, type Item, type Traffic } from '@/proto/store'
import { SelectBox } from '@/ui/FileActions'
import { CloseIcon } from '@/ui/icons'
import { FinderRange, ItemFinder, NothingFound, useItemFinder, type ItemFinderState } from '@/ui/ItemFinder'
import { ItemCell } from '@/ui/ItemCell'
import { Chip, Empty, Facts, Panel, Rows, Stamp, SwitchRow } from '@/ui/kit'
import { ListPager } from '@/ui/ListPager'
import { MoreMenu } from '@/ui/MoreMenu'
import { NumberOf, SwitchOf } from './settings'

const MOST_SHOWN = 3
const count = (n: number) => n.toLocaleString('en-GB')
const edit = (item: Item) => navigate(`/me/items/${item.id}`)

async function change(action: 'retry' | 'complete' | 'reopen', items: readonly Item[]) {
  try {
    const { done } = await actions.changeEntries(action, items)
    if (!done.length) return
    if (action === 'retry') toast.success(AD.worker.queuedToast(done.length))
    if (action === 'complete') toast(AD.worker.completeToast(done.length), { action: { label: FILES.undo, onAction: () => void change('reopen', items.filter((item) => done.includes(item.id))) } })
  } catch {
    toast.error(AD.common.error)
  }
}

export function OnlineChip() {
  const online = useStore((s) => s.worker.online)
  return <Chip tone={online ? 'good' : 'crit'} dot>{online ? AD.common.online : AD.common.offline}</Chip>
}

export function Reasons({ item }: { item: Item }) {
  const tone = isStuck(item) ? 'warn' : 'neutral'
  return <span className="librarian-reasons">{reasonsOf(item).map((reason) => <Chip key={reason} tone={tone}>{AD.worker.reasons[reason]}</Chip>)}</span>
}

function BacklogBar({ finder, selection }: { finder: ItemFinderState; selection: Selection }) {
  const { results } = finder
  const { selected, clear } = selection
  const all = results.length > 0 && selected.length === results.length
  const then = (work: Promise<unknown>) => void work.then(clear)
  return (
    <div className="file-bar">
      <Checkbox checked={all} onChange={(on) => selection.set(results, on)} label={selected.length ? FILES.selected(selected.length) : FILES.selectAll} size="sm" color="#0a6cff" />
      {!selected.length ? <FinderRange finder={finder} /> : (
        <div className="file-bar__actions" role="group" aria-label={FILES.selectionActions}>
          <GlassButton size="md" onClick={() => then(change('retry', selected))}>{AD.worker.retry}</GlassButton>
          <MoreMenu label={FILES.selectionActions} entries={[
            { label: AD.worker.complete, onSelect: () => then(change('complete', selected)) },
            '-',
            { label: FILES.trash, onSelect: () => then(trashItems(selected)), destructive: true },
          ]} />
          <GlassButton size="md" className="more" aria-label={FILES.clearSelection} title={FILES.clearSelection} onClick={clear}><CloseIcon /></GlassButton>
        </div>
      )}
    </div>
  )
}

function BacklogRow({ item, selection }: { item: Item; selection: Selection }) {
  const retry = () => void change('retry', [item])
  const isRetry = retryHelps(item)
  return (
    <tr data-selected={selection.has(item.id) || undefined}>
      <td><span className="item-cell"><SelectBox item={item} selection={selection} /><ItemCell item={item} /></span></td>
      <td className="librarian-backlog__why"><Reasons item={item} /></td>
      <td className="librarian-wide">{item.job.finishedAt ? <Stamp at={item.job.finishedAt} /> : null}</td>
      <td className="librarian-backlog__do"><GlassButton size="md" onClick={isRetry ? retry : () => edit(item)}>{isRetry ? AD.worker.retry : AD.worker.edit}</GlassButton></td>
      <td>
        <MoreMenu row label={FILES.more(item.meta.title)} entries={[
          isRetry ? { label: FILES.edit, onSelect: () => edit(item) } : { label: AD.worker.retry, onSelect: retry },
          { label: AD.worker.complete, onSelect: () => void change('complete', [item]) },
          '-',
          { label: FILES.trash, onSelect: () => void trashItems([item]), destructive: true },
        ]} />
      </td>
    </tr>
  )
}

function Backlog({ items }: { items: readonly Item[] }) {
  const reasons = useMemo(() => countReasons(items), [items])
  const finder = useItemFinder(items, { first: isStuck })
  const { paged } = finder
  const selection = useSelection(finder.results)
  if (!items.length) return <Panel title={AD.worker.backlog}><Empty title={AD.worker.nothingLeft} /></Panel>
  return (
    <Panel title={AD.worker.backlog} actions={<GlassButton size="md" onClick={() => void change('retry', finder.results)} disabled={!finder.results.length}>{AD.worker.retryAll(count(finder.results.length))}</GlassButton>}>
      <ItemFinder finder={finder} label="Search the backlog" reasons={reasons} />
      {paged.total === 0 ? <NothingFound finder={finder} empty={AD.worker.nothingLeft} /> : (
        <div data-paged="">
          <BacklogBar finder={finder} selection={selection} />
          <div className="librarian-table-scroll">
            <table className="librarian-table librarian-backlog">
              <thead><tr><th scope="col">{AD.items.item}</th><th scope="col">{AD.worker.problem}</th><th scope="col" className="librarian-wide">{AD.worker.read}</th><th /><th /></tr></thead>
              <tbody>{paged.items.map((item) => <BacklogRow key={item.id} item={item} selection={selection} />)}</tbody>
            </table>
          </div>
          <ListPager page={paged.page} pages={paged.pages} step={paged.step} label="Backlog pages" />
        </div>
      )}
    </Panel>
  )
}

function Working({ items }: { items: readonly Item[] }) {
  if (!items.length) return <Panel title={AD.worker.working}><Empty title={AD.worker.nothingRunning} /></Panel>
  const rest = items.length - MOST_SHOWN
  return (
    <Panel title={`${AD.worker.working} (${count(items.length)})`}>
      <div className="librarian-list">
        {items.slice(0, MOST_SHOWN).map((item) => {
          const look = WORKER_LOOK[item.job.state]
          return (
            <div className="librarian-list__row" key={item.id}>
              <ItemCell item={item} />
              <Chip tone={look.tone} dot={item.job.state !== 'queued'}>{item.job.state === 'queued' ? look.label : `${look.label} ${item.job.progress}%`}</Chip>
            </div>
          )
        })}
        {rest > 0 && <div className="librarian-list__row librarian-list__rest">{AD.worker.andMore(count(rest))}</div>}
      </div>
    </Panel>
  )
}

const clock = (at: number) => new Date(at).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })

function nowOf({ state, reason, amount, freeUntil }: Traffic) {
  if (freeUntil && state !== 'protect') return AD.worker.until(clock(freeUntil))
  const why = state === 'quiet' ? undefined : AD.worker.why[reason]?.(amount ?? 0)
  return why ? `${AD.worker.states[state]}: ${why}` : AD.worker.states[state]
}

const queueOf = ({ queues }: Traffic) => Object.entries(queues).flatMap(([name, n]) => AD.worker.queues[name]?.(n) ?? []).join(', ')

const runEverything = (on: boolean) => void actions.runEverything(on).catch((failure: Error) => void toast.error(failure.message))

export function WorkerPage() {
  const items = useStore((s) => s.items)
  const worker = useStore((s) => s.worker)
  const settings = useStore((s) => s.settings)
  const traffic = worker.online ? worker.traffic : null
  const live = useMemo(() => items.filter((item) => item.deletedAt === null), [items])
  const working = useMemo(() => live.filter((item) => isBusy(item.job.state)).sort((a, b) => Number(a.job.state === 'queued') - Number(b.job.state === 'queued')), [live])
  const waiting = useMemo(() => live.filter((item) => item.attention), [live])
  return (
    <>
      <div className="pair">
        <Working items={working} />
        <Panel title={AD.nav.settings}>
          <Rows>
            <SwitchOf name="llmEnabled" label={AD.settings.modelCalls} disabled={!settings.hasModel} />
            <NumberOf name="workerConcurrency" />
            {traffic && !traffic.controlsFrom && <SwitchRow label={AD.worker.everything} checked={!!traffic.freeUntil} onChange={runEverything} />}
          </Rows>
          <Facts rows={[
            ...(traffic ? [[AD.worker.now, nowOf(traffic)] as const] : []),
            ...(traffic && queueOf(traffic) ? [[AD.worker.queue, queueOf(traffic)] as const] : []),
            ...(traffic?.controlsFrom ? [[AD.worker.controlsFrom, <Stamp at={traffic.controlsFrom} />] as const] : []),
            [AD.worker.model, settings.hasModel ? worker.model : AD.worker.noKey],
            [AD.worker.version, worker.version],
            ...(worker.online ? [] : [[AD.worker.heartbeat, <Stamp at={worker.lastHeartbeat} />] as const]),
          ]} />
        </Panel>
      </div>
      <Backlog items={waiting} />
    </>
  )
}
