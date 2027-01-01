import { GlassButton } from '@/components/liquid-glass'
import { A } from '@/app/router'
import { FILES } from '@/copy/files'
import { downloadPath, offerVault } from '@/library/file-actions'
import { languageName } from '@/library/names'
import { firstPage, spotOf, type OwnFind } from '@/library/book-pages'
import { openAtLine, startReader, useCanRead } from '@/library/reader'
import { indexed, type UploadMatch } from '@/library/user-library'
import { SECTION_PAGE_SIZE, usePaged } from '@/library/paging'
import { pad, T } from '@/library/copy'
import { KIND_LABEL } from '@/proto/store'
import { BookIcon, DownloadIcon, LocalIcon } from './icons'
import { ListPager } from './ListPager'
import { Cover } from './Cover'
import { Hit, Quote } from './Hit'
import { ReadLink } from './ReadLink'
import { SectionHead } from './SectionHead'
import { INK, SOFT } from './tones'

type Props = { matches: UploadMatch[]; words: string[]; finds: OwnFind[]; isLine: boolean }

export function UploadedResults({ matches, words, finds, isLine }: Props) {
  const all: (UploadMatch | OwnFind)[] = [...matches, ...finds]
  const shown = usePaged(all, words.join(' '), SECTION_PAGE_SIZE, firstPage(matches.length, SECTION_PAGE_SIZE, isLine))
  const canRead = useCanRead()
  const width = Math.max(2, String(all.length).length)
  return (
    <section className="lane" aria-labelledby="mylib-title">
      <SectionHead tone="local" icon={LocalIcon} title={T.sections.local} id="mylib-title" from={shown.from} count={shown.items.length} />
      <ol className="recs">
        {shown.items.map((found, index) => {
          const { item } = found
          const find = 'find' in found ? found.find : null
          const meta = 'meta' in found ? found.meta : indexed(item).meta
          return (
            <li className={find ? 'rec rec--mylib rec--inside' : 'rec rec--mylib'} key={item.id} data-source="UPLOAD">
              <span className="rec__n" aria-hidden>{pad(shown.from + index + 1, width)}</span>
              <A className="rec__cover" to={`/item/${item.id}`} tabIndex={-1} aria-hidden><Cover book={item} sizes="56px" small /></A>
              <div className="rec__body">
                <h4 className="rec__title">
                  <A className="rec__open" data-row="" to={`/item/${item.id}`}><Hit text={meta.title || item.file.name || T.untitled} words={find ? [] : words} /></A>
                </h4>
                {meta.authors.length > 0 && <p className="rec__by"><Hit text={meta.authors.join(' · ')} words={find ? [] : words} /></p>}
                {find ? <Quote line={find.line} /> : (
                  <ul className="chips">
                    {item.file.ext && <li className="chip chip--format">{item.file.ext.toUpperCase()}</li>}
                    {item.kind !== 'book' && <li className="chip">{KIND_LABEL[item.kind] ?? item.kind}</li>}
                    {meta.year != null && <li className="chip">{meta.year}</li>}
                    {meta.language && <li className="chip">{languageName(meta.language)}</li>}
                    {item.file.pages != null && <li className="chip">{item.file.pages} pp</li>}
                  </ul>
                )}
              </div>
              <div className="rec__side">
                {canRead(item) && (find
                  ? <GlassButton size="md" material="tinted" className={INK} icon={<BookIcon />} iconPosition="start" onPointerEnter={startReader} onFocus={startReader} onClick={() => openAtLine(item, find.line.seek, spotOf(find, isLine))}>{FILES.read}</GlassButton>
                  : <GlassButton asChild size="md" material="tinted" className={INK} icon={<BookIcon />} iconPosition="start"><ReadLink item={item}>{FILES.read}</ReadLink></GlassButton>)}
                {!find && (
                  <GlassButton asChild size="md" material="tinted" className={SOFT} icon={<DownloadIcon />} iconPosition="start">
                    <a href={downloadPath(item)} onClick={() => offerVault([item])}>Download</a>
                  </GlassButton>
                )}
              </div>
            </li>
          )
        })}
      </ol>
      <ListPager page={shown.page} pages={shown.pages} step={shown.step} label="Library match pages" className="lane__foot" />
    </section>
  )
}
