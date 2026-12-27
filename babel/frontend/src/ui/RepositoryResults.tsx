import { GlassButton } from '@/components/liquid-glass'
import { A } from '@/app/router'
import { RP } from '@/copy/repositories'
import { pad, T } from '@/library/copy'
import { usePaged } from '@/library/paging'
import { apiAddress, repositoryAddress, splitPath, type RepositoryMatch } from '@/library/repositories'
import { DownloadIcon, RepositoryIcon } from './icons'
import { Hit } from './Hit'
import { ListPager } from './ListPager'
import { SectionHead } from './SectionHead'
import { SOFT } from './tones'

export function RepositoryResults({ matches, words }: { matches: RepositoryMatch[]; words: string[] }) {
  const shown = usePaged(matches, words.join(' '))
  const width = Math.max(2, String(matches.length).length)
  return (
    <section className="lane" aria-labelledby="github-title">
      <SectionHead tone="github" icon={<RepositoryIcon />} title={T.sections.github} id="github-title" from={shown.from} count={shown.items.length} />
      <ol className="recs">
        {shown.items.map((match, index) => <Match key={match.key} match={match} words={words} n={pad(shown.from + index + 1, width)} />)}
      </ol>
      <ListPager page={shown.page} pages={shown.pages} step={shown.step} label="GitHub match pages" className="lane__foot" />
    </section>
  )
}

function Match({ match: { id, repository, private: isPrivate, file }, words, n }: { match: RepositoryMatch; words: string[]; n: string }) {
  const { folder, name } = splitPath(file?.path ?? repository)
  const linkTo = (line?: number) => repositoryAddress(id, file ? { branch: file.branch ?? undefined, path: file.path, line } : {})
  return (
    <li className="rec rec--github">
      <span className="rec__n" aria-hidden>{n}</span>
      <div className="rec__body">
        <h4 className="rec__title"><A className="rec__open" data-row="" to={linkTo(file?.lines[0]?.line)}><Hit text={name} words={words} /></A></h4>
        {file && <p className="rec__by"><Hit text={[repository, folder].filter(Boolean).join(' / ')} words={words} /></p>}
        {file && file.lines.length > 0 && (
          <div className="rec__code">
            {file.lines.map(({ line, text }) => <A key={line} to={linkTo(line)} tabIndex={-1}><span className="rec__line">{line}</span><code><Hit text={text} words={words} /></code></A>)}
          </div>
        )}
        {(file?.branch || !file) && (
          <ul className="chips">
            {!file && <li className="chip">{RP.repository}</li>}
            {!file && isPrivate && <li className="chip">{RP.private}</li>}
            {file?.branch && <li className="chip">{file.branch}</li>}
          </ul>
        )}
      </div>
      <div className="rec__side">
        {file?.tip && (
          <GlassButton asChild size="md" material="tinted" className={SOFT} icon={<DownloadIcon />} iconPosition="start">
            <a href={apiAddress(id, 'raw', { at: file.tip, path: file.path })} download="">{RP.download}</a>
          </GlassButton>
        )}
      </div>
    </li>
  )
}
