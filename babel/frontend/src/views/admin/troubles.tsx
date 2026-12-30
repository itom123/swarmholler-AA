import { useEffect, useState } from 'react'
import { A } from '@/app/router'
import { AD } from '@/copy/admin'
import { LZ, MC } from '@/library/live-copy'
import type { CopiesHost, LiveHost } from '@/library/live-types'
import { send, useStore } from '@/proto/store'
import { ChevronRightIcon } from '@/ui/icons'

export type Trouble = { to: string; text: string }
type Source = Pick<LiveHost, 'last_doctor' | 'circuit'> & { flags: { search_enabled: boolean } }

const isAway = ({ flags, circuit, last_doctor: last }: Source) => flags.search_enabled && (circuit?.state === 'open' || !!last?.error)

function useSourcesAway(): string[] {
  const [away, setAway] = useState<string[]>([])
  useEffect(() => {
    let isShown = true
    void Promise.allSettled([
      send('/api/v2/admin/live', 'GET').then((host: LiveHost) => isAway(host) && LZ.host.title),
      send('/api/v2/admin/manycopies', 'GET').then((host: CopiesHost) => isAway({ ...host, last_doctor: host.health }) && MC.title),
    ]).then((answers) => {
      if (isShown) setAway(answers.flatMap((answer) => (answer.status === 'fulfilled' && answer.value ? [answer.value] : [])))
    })
    return () => { isShown = false }
  }, [])
  return away
}

export function useTroubles(): Trouble[] {
  const online = useStore((s) => s.worker.online)
  const failed = useStore((s) => s.outbox.filter((mail) => mail.status === 'failed').length)
  const mailOff = useStore((s) => s.settings.mailTransport === null)
  const away = useSourcesAway()
  return [
    !online && { to: '/admin/worker', text: AD.overview.workerOffline },
    mailOff ? { to: '/admin/mail', text: AD.overview.mailOff } : failed > 0 && { to: '/admin/mail', text: AD.overview.mailFailed(failed) },
    away.length > 0 && { to: '/admin/sources', text: AD.overview.sourceAway(away) },
  ].filter((trouble) => !!trouble)
}

export function TroubleRow({ trouble }: { trouble: Trouble }) {
  return <A to={trouble.to} className="librarian-list__row librarian-list__row--to"><strong>{trouble.text}</strong><ChevronRightIcon /></A>
}
