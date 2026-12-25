import { GlassButton } from '@/components/liquid-glass'
import { A } from '@/app/router'
import { languageName } from '@/library/names'
import type { UploadMatch } from '@/library/user-library'
import { usePaged } from '@/library/paging'
import { pad, T } from '@/library/copy'
import { KIND_LABEL } from '@/proto/store'
import { CheckIcon, DownloadIcon } from './icons'
import { ListPager } from './ListPager'
import { Hit } from './Hit'
import { SectionHead } from './SectionHead'
import { SOFT } from './tones'

export function UploadedResults({ matches, words }: { matches: UploadMatch[]; words: string[] }) {
  const shown = usePaged(matches, words.join(' '))
  const width = Math.max(2, String(matches.length).length)
  return (
    <section className="lane" aria-labelledby="mylib-title">
      <SectionHead tone="local" icon={<CheckIcon />} title={T.sections.local} id="mylib-title" from={shown.from} count={shown.items.length} />
      <ol className="recs">
        {shown.items.map(({ item, meta }, index) => (
          <li className="rec rec--mylib" key={item.id} data-source="UPLOAD">
            <span className="rec__n" aria-hidden>{pad(shown.from + index + 1, width)}</span>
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
              <GlassButton asChild size="md" material="tinted" className={SOFT} icon={<DownloadIcon />} iconPosition="start">
                <a href={`/api/v2/items/${item.id}/download`}>Download</a>
              </GlassButton>
            </div>
          </li>
        ))}
      </ol>
      <ListPager page={shown.page} pages={shown.pages} step={shown.step} label="Library match pages" className="lane__foot" />
    </section>
  )
}
