import { GlassButton } from '@/components/liquid-glass'
import { A } from '@/app/router'
import { FILES } from '@/copy/files'
import { downloadPath, offerVault } from '@/library/file-actions'
import { languageName } from '@/library/names'
import { useCanRead } from '@/library/reader'
import type { UploadMatch } from '@/library/user-library'
import { usePaged } from '@/library/paging'
import { pad, T } from '@/library/copy'
import { KIND_LABEL } from '@/proto/store'
import { BookIcon, CheckIcon, DownloadIcon } from './icons'
import { ListPager } from './ListPager'
import { Cover } from './Cover'
import { Hit } from './Hit'
import { ReadLink } from './ReadLink'
import { SectionHead } from './SectionHead'
import { INK, SOFT } from './tones'

export function UploadedResults({ matches, words }: { matches: UploadMatch[]; words: string[] }) {
  const shown = usePaged(matches, words.join(' '))
  const canRead = useCanRead()
  const width = Math.max(2, String(matches.length).length)
  return (
    <section className="lane" aria-labelledby="mylib-title">
      <SectionHead tone="local" icon={<CheckIcon />} title={T.sections.local} id="mylib-title" from={shown.from} count={shown.items.length} />
      <ol className="recs">
        {shown.items.map(({ item, meta }, index) => (
          <li className="rec rec--mylib" key={item.id} data-source="UPLOAD">
            <span className="rec__n" aria-hidden>{pad(shown.from + index + 1, width)}</span>
            <A className="rec__cover" to={`/item/${item.id}`} tabIndex={-1} aria-hidden><Cover book={item} sizes="56px" small /></A>
            <div className="rec__body">
              <h4 className="rec__title">
                <A className="rec__open" data-row="" to={`/item/${item.id}`}><Hit text={meta.title || item.file.name || T.untitled} words={words} /></A>
              </h4>
              {meta.authors.length > 0 && <p className="rec__by"><Hit text={meta.authors.join(' · ')} words={words} /></p>}
              <ul className="chips">
                {item.file.ext && <li className="chip chip--format">{item.file.ext.toUpperCase()}</li>}
                {item.kind !== 'book' && <li className="chip">{KIND_LABEL[item.kind] ?? item.kind}</li>}
                {meta.year != null && <li className="chip">{meta.year}</li>}
                {meta.language && <li className="chip">{languageName(meta.language)}</li>}
                {item.file.pages != null && <li className="chip">{item.file.pages} pp</li>}
              </ul>
            </div>
            <div className="rec__side">
              {canRead(item) && <GlassButton asChild size="md" material="tinted" className={INK} icon={<BookIcon />} iconPosition="start"><ReadLink item={item}>{FILES.read}</ReadLink></GlassButton>}
              <GlassButton asChild size="md" material="tinted" className={SOFT} icon={<DownloadIcon />} iconPosition="start">
                <a href={downloadPath(item)} onClick={() => offerVault([item])}>Download</a>
              </GlassButton>
            </div>
          </li>
        ))}
      </ol>
      <ListPager page={shown.page} pages={shown.pages} step={shown.step} label="Library match pages" className="lane__foot" />
    </section>
  )
}
