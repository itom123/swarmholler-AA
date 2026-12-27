import { useState, type ReactNode } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { A, navigate, useRoute } from '@/app/router'
import { BRANCH_RULES, KEPT_REASON, RP } from '@/copy/repositories'
import { copyWithToast } from '@/library/clipboard'
import { usePaged } from '@/library/paging'
import { API, apiAddress, conditionOf, githubAddress, isMoving, LIST, repositoryAddress, spotOf, type Branch, type BranchRule, type Detail, type History, type KeptVersion, type Repository, type Spot, type View } from '@/library/repositories'
import { useLoaded, usePolled } from '@/library/useRepositories'
import { formatSize, send } from '@/proto/store'
import { SearchField } from '@/ui/GlassField'
import { GlassStrip } from '@/ui/GlassStrip'
import { ArrowLeftIcon } from '@/ui/icons'
import { Chip, Empty, Facts, Meter, PageHead, Panel, Rows, Stamp, SwitchRow, useTitle } from '@/ui/kit'
import { ListPager } from '@/ui/ListPager'
import { MoreMenu, type MenuEntry } from '@/ui/MoreMenu'
import { Pager } from '@/ui/Results'
import { FilesView } from './Files'
import { BareSwitch, ChoiceRow, Dim, Failed, Loading, openOutside, RELEASE_CHOICES, RemoveDialog, repositoryEntries, RepositoryChips, save } from './parts'
import { placeOf, VersionPicker, type Place } from './VersionPicker'

const isQuick = ({ repository }: Detail) => isMoving(repository)
const VIEWS: Record<View, string> = { files: RP.files, history: RP.history, backup: RP.backup }
const MANY_BRANCHES = 10

export function RepositoryPage({ id, tabs }: { id: string; tabs: ReactNode }) {
  const route = useRoute()
  const spot = spotOf(route.query)
  const { value, failure, change, retry } = usePolled<Detail>(`${API}/${encodeURIComponent(id)}`, isQuick)
  const [removing, setRemoving] = useState(false)
  useTitle(value?.repository.name ?? RP.title)
  if (!value) return <><PageHead title={RP.title} />{tabs}<Loading failure={failure} onRetry={retry} /></>
  const { repository, branches, kept } = value
  const place = placeOf(branches, repository.defaultBranch, spot)
  const go = (next: Spot) => navigate(repositoryAddress(repository.id, next), { keep: true })
  const remove = () => change((now) => ({ ...now, repository: { ...now.repository, removing: true, wanted: false } }), () => send(`${API}/${repository.id}/copy`, 'DELETE', {}))
  const everything: MenuEntry | false = repository.copiedAt !== null && { label: RP.downloadAll, onSelect: () => save(apiAddress(repository.id, 'bundle')) }
  return (
    <>
      <header className="phead">
        <div className="phead__row">
          <div className="repo-heading">
            <GlassButton asChild size="md" className="repo-back"><A to={LIST} aria-label={RP.title} title={RP.title}><ArrowLeftIcon /></A></GlassButton>
            <h1 className="display repo-title">
              {repository.name}
            </h1>
            <RepositoryChips repository={repository} />
          </div>
          <div className="repo-aside">
            <GlassStrip aria-label={RP.views} value={spot.view} onValueChange={(view: View) => go(view === 'files' ? { view, branch: spot.branch, at: spot.at } : { view, branch: spot.branch, at: view === 'history' ? spot.at : undefined })} options={(Object.keys(VIEWS) as View[]).map((view) => ({ value: view, label: VIEWS[view] }))} size="md" />
            <MoreMenu label={RP.more(repository.name)} entries={repositoryEntries(repository, () => setRemoving(true), [everything])} />
          </div>
        </div>
      </header>
      {tabs}
      {conditionOf(repository) === 'copying' && <Meter label={RP.on(repository.name)} share={repository.share || null} />}
      {spot.view === 'backup' ? <BackupView detail={value} change={change} />
        : !place.commit ? <Panel><Empty title={repository.copiedAt === null ? RP.noCopy : RP.noFiles} /></Panel>
        : spot.view === 'history' ? <HistoryView key={place.commit} repository={repository} place={place} branches={branches} kept={kept} go={go} />
        : <FilesView repository={repository} place={place} branches={branches} spot={spot} go={go} />}
      {removing && <RemoveDialog repository={repository} onConfirm={remove} onClose={() => setRemoving(false)} />}
    </>
  )
}

type VersionProps = { repository: Repository; commit: string; subject: string; author: string; at: number | null; branch?: string; chip?: string }

function VersionRow({ repository, commit, subject, author, at, branch, chip }: VersionProps) {
  const name = subject || commit.slice(0, 7)
  return (
    <li className="repo-version">
      <span className="item-cell__text">
        <span className="item-cell__title"><A className="item-cell__title" data-row="" to={repositoryAddress(repository.id, { at: commit })}>{name}</A>{chip && <Chip>{chip}</Chip>}</span>
        <span className="item-cell__kind handles">{branch && <span>{branch}</span>}{author && <span>{author}</span>}<span className="mono">{commit.slice(0, 7)}</span></span>
      </span>
      <Stamp at={at} />
      <MoreMenu
        label={RP.more(name)}
        entries={[
          { label: RP.downloadZip, onSelect: () => save(apiAddress(repository.id, 'archive', { at: commit })) },
          repository.onGithub === 'yes' && { label: RP.openGithub, onSelect: () => openOutside(githubAddress(repository, commit)) },
          { label: RP.copyId, onSelect: () => void copyWithToast(commit, RP.idCopied) },
        ]}
      />
    </li>
  )
}

function HistoryView({ repository, place, branches, kept, go }: { repository: Repository; place: Place; branches: Branch[]; kept: KeptVersion[]; go: (spot: Spot) => void }) {
  const [skips, setSkips] = useState([0])
  const history = useLoaded<History>(apiAddress(repository.id, 'history', { at: place.commit!, skip: skips.at(-1) || undefined }))
  const old = usePaged(kept)
  const commits = history.value?.commits ?? []
  return (
    <>
      {kept.length > 0 && (
        <Panel title={RP.replacedVersions}>
          <div data-paged="">
            <ul className="repo-versions">
              {old.items.map((entry) => <VersionRow key={`${entry.branch} ${entry.keptAt} ${entry.commit}`} repository={repository} commit={entry.commit} subject={entry.subject} author={entry.author} at={entry.keptAt} branch={entry.branch} chip={KEPT_REASON[entry.reason]} />)}
            </ul>
            <ListPager page={old.page} pages={old.pages} step={old.step} label="Replaced version pages" />
          </div>
        </Panel>
      )}
      <Panel toolbar={<VersionPicker place={place} branches={branches} onPick={(branch) => go({ view: 'history', branch })} onLatest={() => go({ view: 'history' })} onBranches={() => go({ view: 'backup' })} />}>
        {history.failure ? <Failed text={history.failure} onRetry={history.retry} /> : (
          <div data-paged="">
            <Dim on={history.stale}>
              <ul className="repo-versions">
                {commits.map((entry) => <VersionRow key={entry.commit} repository={repository} commit={entry.commit} subject={entry.subject} author={entry.author} at={entry.committedAt} />)}
              </ul>
            </Dim>
            {(skips.length > 1 || history.value?.more) && (
              <footer className="paged__foot">
                <Pager label={`${skips.length}`} ariaLabel="History pages" canPrev={skips.length > 1} canNext={!!history.value?.more} busy={history.stale} onPrev={() => setSkips((now) => now.slice(0, -1))} onNext={() => setSkips((now) => [...now, now.at(-1)! + commits.length])} />
              </footer>
            )}
          </div>
        )}
      </Panel>
    </>
  )
}

type Change = (guess: (value: Detail) => Detail, work: () => Promise<unknown>) => Promise<boolean>

function BackupView({ detail, change }: { detail: Detail; change: Change }) {
  const { repository, branches } = detail
  const [words, setWords] = useState('')
  const needle = words.trim().toLowerCase()
  const listed = branches.filter((branch) => (branch.onGithub || branch.tip) && branch.name.toLowerCase().includes(needle))
  const shown = usePaged(listed, needle)
  const rule = repository.branchRuleNow
  const isOn = (branch: Branch) => (rule === 'all' ? true : rule === 'main' ? branch.name === repository.defaultBranch : branch.chosen)
  const here = repository.onGithub === 'yes' && !repository.removing
  const patch = (body: object, guess: Partial<Repository>, turn: (branch: Branch) => Branch = (branch) => branch) => void change(
    (now) => ({ ...now, repository: { ...now.repository, ...guess }, branches: now.branches.map(turn) }),
    () => send(`${API}/${repository.id}`, 'PATCH', body),
  )
  const setRule = (branchRule: BranchRule) => patch({ branchRule }, { branchRule, branchRuleNow: branchRule }, (branch) => (branchRule === 'chosen' ? { ...branch, chosen: isOn(branch) } : branch))
  const turnBranch = (name: string, wanted: boolean) => patch({ branch: { name, wanted } }, { branchRule: 'chosen', branchRuleNow: 'chosen' }, (branch) => ({ ...branch, chosen: branch.name === name ? wanted : isOn(branch) }))
  return (
    <div className="pair pair--top">
      <Panel title={RP.branches} actions={<GlassStrip aria-label={RP.branches} value={rule} onValueChange={(next: BranchRule) => { if (next !== rule) setRule(next) }} options={(Object.keys(BRANCH_RULES) as BranchRule[]).map((value) => ({ value, label: BRANCH_RULES[value] }))} size="md" />}>
        {branches.length > MANY_BRANCHES && <div className="librarian-search"><SearchField label={RP.findBranch} name="branch-search" value={words} onChange={setWords} /></div>}
        {listed.length === 0 ? <Empty title={branches.length ? RP.noMatch : RP.noFiles} /> : (
          <div data-paged="">
            <ul className="repo-versions">
              {shown.items.map((branch) => (
                <li key={branch.name} className="repo-version">
                  <span className="item-cell__text">
                    {branch.tip ? <A className="item-cell__title" data-row="" to={repositoryAddress(repository.id, { branch: branch.name })}>{branch.name}</A> : <span className="item-cell__title">{branch.name}</span>}
                    {branch.subject && <span className="item-cell__kind repo-about">{branch.subject}</span>}
                  </span>
                  {branch.tip && <Stamp at={branch.committedAt} />}
                  <BareSwitch label={RP.on(branch.name)} checked={isOn(branch)} disabled={!here || !repository.wanted} onChange={(wanted) => turnBranch(branch.name, wanted)} />
                </li>
              ))}
            </ul>
            <ListPager page={shown.page} pages={shown.pages} step={shown.step} label="Branch pages" />
          </div>
        )}
      </Panel>
      <div>
        <Panel title={RP.facts}>
          <Rows>
            <SwitchRow label={RP.wanted} checked={repository.wanted} disabled={!here} onChange={(wanted) => patch({ wanted }, { wanted })} />
            <ChoiceRow label={RP.releases} value={repository.releaseRuleNow} options={RELEASE_CHOICES} onChange={(releaseRule) => patch({ releaseRule }, { releaseRule, releaseRuleNow: releaseRule })} />
          </Rows>
          <Facts rows={factsOf(repository)} />
        </Panel>
      </div>
    </div>
  )
}

function factsOf(repository: Repository): [string, ReactNode][] {
  const rows: [string, ReactNode, boolean][] = [
    [RP.copied, <Stamp at={repository.copiedAt} />, repository.copiedAt !== null],
    [RP.checked, <Stamp at={repository.checkedAt} />, repository.checkedAt !== null],
    [RP.repaired, <Stamp at={repository.repairedAt} />, repository.repairedAt !== null],
    [RP.size, formatSize(repository.size), repository.size > 0],
    [RP.issues, repository.issues, repository.issues > 0],
    [RP.pulls, repository.pulls, repository.pulls > 0],
    [RP.releaseNotes, repository.releases, repository.releases > 0],
    [RP.submodules, <Chip tone="warn">{RP.notCopied}</Chip>, repository.submodules > 0],
    [RP.largeFiles, <Chip tone="warn">{RP.notCopied}</Chip>, repository.largeFiles],
  ]
  return rows.filter(([, , known]) => known).map(([label, value]) => [label, value])
}
