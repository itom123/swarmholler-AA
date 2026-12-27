import { useMemo, useState, type ReactNode } from 'react'
import { GlassButton, GlassLayer } from '@/components/liquid-glass'
import { A, useRoute } from '@/app/router'
import { BRANCH_RULES, KEEP, RP, TROUBLE } from '@/copy/repositories'
import { copyWithToast } from '@/library/clipboard'
import { usePaged } from '@/library/paging'
import { API, conditionOf, isMoving, matching, repositoryAddress, totalsOf, type Choices, type KeepDays, type Overview, type Repository } from '@/library/repositories'
import { ageStamp, fullStamp } from '@/library/time'
import { usePolled } from '@/library/useRepositories'
import { formatSize, send } from '@/proto/store'
import { ConfirmDialog } from '@/ui/ConfirmDialog'
import { SearchField } from '@/ui/GlassField'
import { RepositoryIcon } from '@/ui/icons'
import { Empty, Meter, Notice, PageHead, Panel, Rows, Stamp, Stat, SwitchRow } from '@/ui/kit'
import { ListPager } from '@/ui/ListPager'
import { MoreMenu } from '@/ui/MoreMenu'
import { BareSwitch, ChoiceRow, Loading, RELEASE_CHOICES, RemoveDialog, repositoryEntries, RepositoryChips } from './parts'
import { RepositoryPage } from './Repository'
import './repositories.css'

const isQuick = ({ repositories }: Overview) => repositories.some(isMoving)

export function Repositories({ tabs }: { tabs: ReactNode }) {
  const id = useRoute().parts[2]
  return id ? <RepositoryPage key={id} id={id} tabs={tabs} /> : <ListPage tabs={tabs} />
}

function LiveChip({ keeper }: { keeper: Overview['keeper'] }) {
  const look = !keeper.online ? 'stopped' : keeper.trouble ? 'waits' : 'live'
  return <span className="repo-live" data-look={look} data-glass-host="" role="status"><GlassLayer swell={false} /><span>{RP[look]}</span></span>
}

function ListPage({ tabs }: { tabs: ReactNode }) {
  const { value, failure, change, retry } = usePolled<Overview>(API, isQuick)
  const [words, setWords] = useState('')
  const [removing, setRemoving] = useState<Repository | null>(null)
  const repositories = useMemo(() => value?.repositories ?? [], [value])
  const found = useMemo(() => matching(repositories, words), [repositories, words])
  const shown = usePaged(found, words)
  if (!value) return <><PageHead title={RP.title} />{tabs}<Loading failure={failure} onRetry={retry} /></>
  const { keeper, choices } = value
  const totals = totalsOf(repositories)
  const patch = (id: number, facts: Partial<Repository>) => (now: Overview): Overview => ({ ...now, repositories: now.repositories.map((entry) => (entry.id === id ? { ...entry, ...facts } : entry)) })
  const turn = (repository: Repository, wanted: boolean) => void change(patch(repository.id, { wanted }), () => send(`${API}/${repository.id}`, 'PATCH', { wanted }))
  const remove = (repository: Repository) => change(patch(repository.id, { removing: true, wanted: false }), () => send(`${API}/${repository.id}/copy`, 'DELETE', {}))
  const choose = (choice: Partial<Choices>) => void change((now) => ({ ...now, choices: { ...now.choices, ...choice } }), () => send(API, 'PATCH', choice))
  return (
    <>
      <PageHead title={RP.title} aside={<LiveChip keeper={keeper} />} />
      {tabs}
      <div className="stats">
        <Stat label={RP.safe} value={`${totals.safe} / ${totals.wanted}`} />
        <Stat label={RP.changed} value={totals.changedAt ? <time dateTime={new Date(totals.changedAt).toISOString()} title={fullStamp(totals.changedAt)}>{RP.ago(ageStamp(Date.now() - totals.changedAt))}</time> : '—'} />
        <Stat label={RP.size} value={totals.size ? formatSize(totals.size) : '—'} />
        <Stat label={RP.free} value={keeper.free === null ? '—' : formatSize(keeper.free)} tone={keeper.trouble === 'disk_full' ? 'crit' : undefined} />
        {totals.late > 0 && <Stat label={RP.attention} value={totals.late} tone="crit" />}
      </div>
      {keeper.trouble && TROUBLE[keeper.trouble] && <Notice tone="warn">{TROUBLE[keeper.trouble]}</Notice>}
      <Panel>
        <div className="librarian-search"><SearchField label={RP.find} name="repository-search" value={words} onChange={setWords} /></div>
        {found.length === 0 ? <Empty title={repositories.length ? RP.noMatch : RP.none} /> : (
          <div data-paged="">
            <div className="librarian-table-scroll">
              <table className="librarian-table repo-table">
                <thead><tr><th scope="col">{RP.repository}</th><th scope="col">{RP.branches}</th><th scope="col">{RP.pushed}</th><th scope="col" className="librarian-wide">{RP.size}</th><th scope="col">{RP.safe}</th><th /></tr></thead>
                <tbody>{shown.items.map((entry) => <Row key={entry.id} repository={entry} onTurn={(wanted) => turn(entry, wanted)} onRemove={() => setRemoving(entry)} />)}</tbody>
              </table>
            </div>
            <ListPager page={shown.page} pages={shown.pages} step={shown.step} label="Repository pages" />
          </div>
        )}
      </Panel>
      <Options choices={choices} folder={keeper.root} onChoose={choose} />
      {removing && <RemoveDialog repository={removing} onConfirm={() => remove(removing)} onClose={() => setRemoving(null)} />}
    </>
  )
}

function Row({ repository, onTurn, onRemove }: { repository: Repository; onTurn: (wanted: boolean) => void; onRemove: () => void }) {
  const { id, name, description, onGithub, removing, copiedAt, branches, share, size, pushedAt, wanted } = repository
  const copying = conditionOf(repository) === 'copying'
  return (
    <tr>
      <td>
        <span className="item-cell">
          <span className="repo-tile" aria-hidden><RepositoryIcon /></span>
          <span className="item-cell__text">
            <span className="item-cell__title"><A className="item-cell__title" data-row="" to={repositoryAddress(id, copiedAt === null ? { view: 'backup' } : {})}>{name}</A><RepositoryChips repository={repository} /></span>
            {copying ? <Meter label={RP.on(name)} share={share || null} /> : description && <span className="item-cell__kind repo-about">{description}</span>}
          </span>
        </span>
      </td>
      <td data-label={RP.branches}>{branches || ''}</td>
      <td><Stamp at={pushedAt} /></td>
      <td className="librarian-wide">{size ? formatSize(size) : ''}</td>
      <td className="repo-on"><BareSwitch label={RP.on(name)} checked={wanted} disabled={onGithub !== 'yes' || removing} onChange={onTurn} /></td>
      <td><MoreMenu label={RP.more(name)} entries={repositoryEntries(repository, onRemove)} /></td>
    </tr>
  )
}

const COMMON_BRANCHES = [['main', BRANCH_RULES.main], ['all', BRANCH_RULES.all]] as const
const KEPT_FOR = [['90', KEEP[90]], ['365', KEEP[365]], ['0', KEEP[0]]] as const
const daysOf = (keep: KeepDays) => keep || Infinity

function Options({ choices, folder, onChoose }: { choices: Choices; folder: string; onChoose: (choice: Partial<Choices>) => void }) {
  const [shorter, setShorter] = useState<KeepDays | null>(null)
  const keep = (value: string) => {
    const next = Number(value) as KeepDays
    if (daysOf(next) < daysOf(choices.keepDays)) setShorter(next)
    else onChoose({ keepDays: next })
  }
  return (
    <Panel title={RP.options}>
      <Rows>
        <SwitchRow label={RP.newOnes} checked={choices.newRepositories} onChange={(newRepositories) => onChoose({ newRepositories })} />
        <ChoiceRow label={RP.branches} value={choices.branches} options={COMMON_BRANCHES} onChange={(branches) => onChoose({ branches })} />
        <ChoiceRow label={RP.releases} value={choices.releases} options={RELEASE_CHOICES} onChange={(releases) => onChoose({ releases })} />
        <ChoiceRow label={RP.keep} value={String(choices.keepDays) as '0' | '90' | '365'} options={KEPT_FOR} onChange={keep} />
        {folder && (
          <div className="row row--choice">
            <span className="row__label">{RP.folder}</span>
            <span className="repo-folder">
              <span className="mono">{folder}</span>
              <GlassButton size="md" onClick={() => void copyWithToast(folder, RP.folderCopied)} aria-label={RP.copyFolder}>{RP.copy}</GlassButton>
            </span>
          </div>
        )}
      </Rows>
      {shorter !== null && <ConfirmDialog title={RP.shorterTitle} text={RP.shorterText(shorter)} confirm={RP.shorter} onConfirm={() => onChoose({ keepDays: shorter })} onClose={() => setShorter(null)} />}
    </Panel>
  )
}
