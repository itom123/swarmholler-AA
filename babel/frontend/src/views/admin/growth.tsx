import { useEffect, useMemo, useState } from 'react'
import { AD } from '@/copy/admin'
import { send } from '@/proto/store'
import { Panel, Stamp } from '@/ui/kit'

type Topic = { name: string; books: number; more?: number; ready: number }
type Growth = { orders: { ended: number; arrived: number; minutes: number | null }; promises: { made: number; kept: number }; seconds: number | null; measuredAt: string | null; topics: Topic[] }

const G = AD.growth
const DEEP = 20
const FEW = 8

function useGrowth(): Growth | null {
  const [growth, setGrowth] = useState<Growth | null>(null)
  useEffect(() => {
    let isShown = true
    void send('/api/v2/admin/growth', 'GET').then((said: Growth) => { if (isShown) setGrowth(said) }, () => undefined)
    return () => { isShown = false }
  }, [])
  return growth
}

const share = (part: number, whole: number) => (whole ? G.of(part, whole) : '—')
const isBroken = (kept: number, made: number) => made >= DEEP && kept < made * 0.95

function TopicRow({ name, books, more = 0, ready }: Topic) {
  return (
    <tr>
      <th scope="row">{name}</th>
      <td className="growth__bar"><span className="librarian-meter" aria-hidden><span style={{ width: `${Math.min(100, (books / DEEP) * 100)}%` }} hidden={!books} /></span></td>
      <td>{more > 0 && <span className="growth__more">+{more}</span>}{books}</td>
      <td>{ready}</td>
    </tr>
  )
}

export function GrowthPanel() {
  const growth = useGrowth()
  const [isLong, setLong] = useState(false)
  const topics = useMemo(() => [...(growth?.topics ?? [])].sort((a, b) => a.books - b.books || b.ready - a.ready), [growth])
  if (!growth || !topics.length && !growth.orders.ended) return null
  const { orders, promises, seconds, measuredAt } = growth
  const shown = isLong ? topics : topics.slice(0, FEW)
  const rest = topics.length - shown.length
  return (
    <Panel title={G.title} actions={measuredAt && <span className="librarian-muted"><Stamp at={Date.parse(measuredAt)} /></span>}>
      <dl className="librarian-sums">
        <div><dt>{G.arrived}</dt><dd>{share(orders.arrived, orders.ended)}</dd></div>
        <div data-tone={isBroken(promises.kept, promises.made) ? 'warn' : undefined}><dt>{G.kept}</dt><dd>{share(promises.kept, promises.made)}</dd></div>
        <div><dt>{G.time}</dt><dd>{orders.minutes === null ? '—' : G.minutes(orders.minutes)}</dd></div>
        <div><dt>{G.search}</dt><dd>{seconds === null ? '—' : G.seconds(seconds)}</dd></div>
      </dl>
      {topics.length > 0 && (
        <table className="growth">
          <thead><tr><th scope="col">{G.topic}</th><th /><th scope="col">{G.books}</th><th scope="col">{G.ready}</th></tr></thead>
          <tbody>{shown.map((topic) => <TopicRow key={topic.name} {...topic} />)}</tbody>
        </table>
      )}
      {rest > 0 && <button type="button" className="growth__rest" aria-label={G.all(topics.length)} onClick={() => setLong(true)}>+{rest}</button>}
    </Panel>
  )
}
