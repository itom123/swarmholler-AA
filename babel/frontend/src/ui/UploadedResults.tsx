import { GlassButton } from '@/components/liquid-glass'
import { navigate } from '@/app/router'
import type { UploadMatch } from '@/library/user-library'
import { usePaged } from '@/library/paging'
import { pad } from '@/library/copy'
import { KIND_LABEL } from '@/proto/store'
import { CheckIcon, DownloadIcon } from './icons'
import { ListPager } from './ListPager'
import { Hit } from './Results'

const SOFT = 'bg-black/[0.06] text-[#1d1d1f] dark:bg-white/10 dark:text-white'

type Props = {
  matches: UploadMatch[]
  words: string[]
  demo?: boolean
}

export function UploadedResults({ matches, words, demo = false }: Props) {
  const shown = usePaged(matches, words.join(' '))
  if (!matches.length) return null
  const width = String(matches.length).length > 2 ? String(matches.length).length : 2
  return (
    <section id="sec-library" className="mylib" aria-labelledby="mylib-title" data-box="B7-up" data-paged="">
      <header className="mylib__head">
        <span className="mylib__orb" aria-hidden>
          <CheckIcon />
        </span>
        <div>
          <h3 id="mylib-title" className="mylib__title">
              In the library
          </h3>
          <p className="mylib__meta">
            {matches.length} local {matches.length === 1 ? 'match' : 'matches'} · already on the library host · shown before Source Z
          </p>
        </div>
      </header>
      <ol className="recs recs--mylib">
        {shown.items.map(({ item, meta }, index) => {
          const title = meta.title || item.file.name || 'Untitled'
          const authors = meta.authors.length ? meta.authors.join(' · ') : 'Unknown author'
          const open = () => navigate(`/item/${item.id}`)
          return (
            <li className={`rec rec--mylib${demo ? ' rec--no-side' : ''}`} key={item.id} data-source="UPLOAD">
              <span className="rec__n rec__n--mylib" aria-hidden>
                {pad(shown.from + index + 1, width)}
              </span>
              <div className="rec__body">
                <h4 className="rec__title">
                  <button type="button" className="mylib-row__title" onClick={open}>
                    <Hit text={title} words={words} />
                  </button>
                </h4>
                <p className="rec__by" data-missing={meta.authors.length ? undefined : ''}>
                  <Hit text={authors} words={words} />
                </p>
                <ul className="chips">
                  {meta.year != null && <li className="chip">{meta.year}</li>}
                  {meta.language && <li className="chip">{meta.language}</li>}
                  {item.file.ext && <li className="chip chip--format">{item.file.ext.toUpperCase()}</li>}
                  {item.file.pages != null && <li className="chip">{item.file.pages} pp</li>}
                  <li className="chip">{KIND_LABEL[item.kind] ?? item.kind}</li>
                  <li className="chip chip--file">
                    <CheckIcon className="size-3.5" />
                    In the library · local
                  </li>
                </ul>
              </div>
              {!demo && (
                <div className="rec__side">
                  <div className="acts">
                    <GlassButton asChild size="md" material="tinted" className={SOFT} icon={<DownloadIcon />} iconPosition="start">
                      <a href={`/api/v2/items/${item.id}/download`}>Download</a>
                    </GlassButton>
                  </div>
                </div>
              )}
            </li>
          )
        })}
      </ol>
      <ListPager page={shown.page} pages={shown.pages} step={shown.step} label="Library match pages" className="mylib__foot" />
    </section>
  )
}
