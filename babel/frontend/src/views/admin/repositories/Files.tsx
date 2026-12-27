import { useLayoutEffect, useMemo, useRef } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { A } from '@/app/router'
import { RP } from '@/copy/repositories'
import { copyWithToast } from '@/library/clipboard'
import { apiAddress, blocksOf, crumbsOf, githubAddress, repositoryAddress, type Branch, type Entry, type Look, type Repository, type Spot } from '@/library/repositories'
import { useLoaded } from '@/library/useRepositories'
import { formatSize } from '@/proto/store'
import { ChevronRightIcon, DocumentIcon, DownloadIcon, ExternalIcon, FolderIcon, RepositoryIcon } from '@/ui/icons'
import { Empty, Panel } from '@/ui/kit'
import { MoreMenu } from '@/ui/MoreMenu'
import { SOFT } from '@/ui/tones'
import { Dim, Failed, openOutside, save } from './parts'
import { VersionPicker, type Place } from './VersionPicker'

type Props = { repository: Repository; place: Place; branches: Branch[]; spot: Spot; go: (spot: Spot) => void }

const LINE_PX = 20
const ICON: Record<Entry['kind'], React.ReactNode> = { folder: <FolderIcon />, file: <DocumentIcon />, link: <ExternalIcon />, module: <RepositoryIcon /> }

export function FilesView({ repository, place, branches, spot, go }: Props) {
  const commit = place.commit!
  const { path } = spot
  const look = useLoaded<Look>(apiAddress(repository.id, 'look', { at: commit, path }))
  const at: Spot = place.isLatest ? { branch: spot.branch } : { at: commit }
  const linkTo = (next: string | undefined) => repositoryAddress(repository.id, { ...at, path: next })
  const crumbs = crumbsOf(path)
  const { value } = look
  const file = value?.kind === 'file' && !look.stale ? value : null
  const raw = () => save(apiAddress(repository.id, 'raw', { at: commit, path }))
  return (
    <Panel
      toolbar={<VersionPicker place={place} branches={branches} onPick={(branch) => go({ branch, path })} onLatest={() => go({ path })} onBranches={() => go({ view: 'backup' })} />}
      actions={(
        <>
          {file && <GlassButton size="md" material="tinted" className={SOFT} icon={<DownloadIcon />} iconPosition="start" onClick={raw}>{RP.download}</GlassButton>}
          <MoreMenu
            label={RP.more(crumbs.at(-1)?.name ?? repository.name)}
            entries={[
              !!file?.text && { label: RP.copyText, onSelect: () => void copyWithToast(file.text!, RP.textCopied) },
              !!path && { label: RP.copyPath, onSelect: () => void copyWithToast(path, RP.pathCopied) },
              repository.onGithub === 'yes' && { label: RP.openGithub, onSelect: () => openOutside(githubAddress(repository, commit, path, !file)) },
              '-',
              { label: RP.downloadZip, onSelect: () => save(apiAddress(repository.id, 'archive', { at: commit })) },
            ]}
          />
        </>
      )}
    >
      {crumbs.length > 0 && (
        <nav className="repo-crumbs" aria-label="Folders">
          <A to={linkTo(undefined)}>{repository.name}</A>
          {crumbs.map((crumb, index) => <span key={crumb.path}><ChevronRightIcon />{index === crumbs.length - 1 ? <span aria-current="page">{crumb.name}</span> : <A to={linkTo(crumb.path)}>{crumb.name}</A>}</span>)}
        </nav>
      )}
      {look.failure ? <Failed text={look.failure} onRetry={look.retry} />
        : !value ? <div className="repo-wait" aria-busy />
        : (
          <Dim on={look.stale}>
            {value.kind === 'folder' ? <Folder entries={value.entries} base={look.stale ? undefined : path} linkTo={linkTo} />
              : value.text ? <Text key={look.address} text={value.text} line={spot.line} />
              : <Empty title={value.tooLarge ? RP.tooLarge : value.text === '' ? RP.emptyFile : RP.notText} />}
          </Dim>
        )}
    </Panel>
  )
}

function Folder({ entries, base, linkTo }: { entries: Entry[]; base: string | undefined; linkTo: (path: string) => string }) {
  if (!entries.length) return <Empty title={RP.emptyFolder} />
  return (
    <ul className="repo-files">
      {entries.map(({ name, kind, size }) => (
        <li key={name} className="repo-file" data-kind={kind}>
          <span className="repo-file__icon" aria-hidden>{ICON[kind]}</span>
          {kind === 'module' ? <span className="repo-file__name">{name}</span> : <A className="repo-file__name" data-row="" to={linkTo(base ? `${base}/${name}` : name)}>{name}</A>}
          <span className="repo-file__size">{kind === 'module' ? RP.submodule : kind === 'link' ? RP.link : size ? formatSize(size) : size === 0 ? '0\u00a0KB' : ''}</span>
        </li>
      ))}
    </ul>
  )
}

function Text({ text, line }: { text: string; line: number | undefined }) {
  const { blocks, lines } = useMemo(() => blocksOf(text), [text])
  const box = useRef<HTMLDivElement>(null)
  const marked = line && line <= lines ? line : null
  useLayoutEffect(() => {
    if (marked && box.current) box.current.scrollTop = (marked - 1) * LINE_PX - box.current.clientHeight / 2
  }, [marked])
  return (
    <div ref={box} className="repo-text" tabIndex={0} role="region" aria-label={RP.files} style={{ '--digits': String(lines).length } as React.CSSProperties}>
      <div className="repo-text__inner">
        {marked && <span className="repo-text__mark" style={{ '--line': marked - 1 } as React.CSSProperties} aria-hidden />}
        {blocks.map(({ from, count, numbers, code }) => (
          <div key={from} className="repo-text__block" style={{ '--count': count } as React.CSSProperties}>
            <pre className="repo-text__numbers" aria-hidden>{numbers}</pre>
            <pre className="repo-text__code">{code}</pre>
          </div>
        ))}
      </div>
    </div>
  )
}
