import { Fragment, useEffect, useRef, useState } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { GlassDialog, GlassDialogClose, GlassDialogContent, GlassDialogDescription, GlassDialogFooter, GlassDialogIcon, GlassDialogTitle } from '@/components/liquid-glass/glass-dialog'
import Switch from '@/components/liquid-glass/controls/Switch'
import { toast } from '@/app/toast'
import { MB, memberFill } from '@/copy/member'
import { agentName, APPS, CONNECTORS, HIDDEN_KEY, serverAt, setupFor, type Agent, type AgentApp, type Leave } from '@/library/agent-desk'
import { copyLater, copyWithToast } from '@/library/clipboard'
import { allow, connectAgent, removeAgent, useAgents } from '@/library/desk'
import { moneyLeft } from '@/library/money'
import { useStore } from '@/proto/store'
import { ConfirmDialog } from '@/ui/ConfirmDialog'
import { GlassStrip } from '@/ui/GlassStrip'
import { CheckIcon, CopyIcon, IndexIcon, PlusIcon } from '@/ui/icons'
import { Panel, Stamp } from '@/ui/kit'
import { MoreMenu } from '@/ui/MoreMenu'
import { SourceOrb, type SourceIcon, type SourceTone } from '@/ui/SourceOrb'
import './agents.css'

const W = MB.agents
const COPIED_MS = 1800
const sayWhy = (failure: unknown) => { toast.error((failure instanceof Error && failure.message) || W.failed) }

function Setup({ text }: { text: string }) {
  const parts = text.split(/(--\S+|ba_\S{12,43}?(?=["\s]|$))/)
  return <code className="setup__code" tabIndex={0}>{parts.map((part, index) => (index % 2 ? <span key={index} data-key={part.startsWith('ba_') || undefined}>{part}</span> : part))}</code>
}

function LeaveRow({ tone, icon, label, limit, isOn, onChange }: { tone: SourceTone; icon: SourceIcon; label: string; limit: string; isOn: boolean; onChange: (next: boolean) => void }) {
  return (
    <div className="connect__leave">
      <SourceOrb tone={isOn ? tone : 'index'} icon={icon} />
      <span className="connect__limit">{limit}</span>
      <Switch label={label} labelSide="left" checked={isOn} onChange={onChange} color="#0a6cff" />
    </div>
  )
}

function ConnectDialog({ viewerId, onClose }: { viewerId: number | null; onClose: () => void }) {
  const [app, setApp] = useState<AgentApp>('claude')
  const [leave, setLeave] = useState<Leave>({ mayLookBeyond: false, mayOrder: false })
  const [made, setMade] = useState<{ id: string; key: string } | null>(null)
  const [isPlain, setPlain] = useState(false)
  const [isCopied, setCopied] = useState(false)
  const [isIn, setIn] = useState(false)
  const agents = useAgents(viewerId, made !== null && !isIn)
  const deep = useStore((s) => s.deepIndex)
  const stays = useRef(false)
  const making = useRef<ReturnType<typeof connectAgent> | null>(null)
  const agent = agents?.find(({ id }) => id === made?.id)
  const { origin } = location
  const key = (isPlain && made?.key) || HIDDEN_KEY
  const words = W.app[app]

  useEffect(() => { if (agent?.lastUsedAt) setIn(true) }, [agent?.lastUsedAt])
  useEffect(() => {
    if (!isCopied) return
    const timer = window.setTimeout(setCopied, COPIED_MS, false)
    return () => clearTimeout(timer)
  }, [isCopied])

  const copy = async () => {
    const agentMade = making.current ??= connectAgent(words.name, leave)
    const done = copyLater(agentMade.then((fresh) => setupFor(app, origin, fresh.key))).catch(() => false)
    try { setMade(await agentMade) } catch (failure) {
      making.current = null
      return sayWhy(failure)
    }
    if (await done) setCopied(true)
    else setPlain(true)
  }
  const onOpenChange = (open: boolean) => {
    const isKept = stays.current
    stays.current = false
    if (!open && !isKept) onClose()
  }
  const change = (what: keyof Leave) => (isOn: boolean) => {
    setLeave((all) => ({ ...all, [what]: isOn }))
    void making.current?.then(({ id }) => allow(id, { [what]: isOn })).catch((failure) => { setLeave((all) => ({ ...all, [what]: !isOn })); sayWhy(failure) })
  }

  return (
    <GlassDialog open onOpenChange={onOpenChange}>
      <GlassDialogContent className="connect" tint={0.82}>
        {isIn && <GlassDialogIcon className="connect__done"><CheckIcon /></GlassDialogIcon>}
        <GlassDialogTitle>{isIn ? memberFill(W.connected, { name: agent ? agentName(agent) : words.name }) : W.connectTitle}</GlassDialogTitle>
        <GlassDialogDescription>{isIn ? W.ask : W.promise}</GlassDialogDescription>
        {!isIn && (
          <>
            <GlassStrip className="glass-strip--fill connect__apps" aria-label={W.apps} value={app} onValueChange={(next: AgentApp) => { setApp(next); setCopied(false) }} options={APPS.map((value) => ({ value, label: W.app[value].name }))} size="md" />
            <div className="setup" data-waits={made !== null || undefined}>
              {app !== 'code' && (
                <div className="setup__line">
                  <code className="setup__code">{serverAt(origin)}</code>
                  <button type="button" className="setup__copy" aria-label={W.copyAddress} title={W.copyAddress} onClick={() => void copyWithToast(serverAt(origin), W.addressCopied)}><CopyIcon /></button>
                </div>
              )}
              <Setup text={setupFor(app, origin, key)} />
            </div>
            <p className="connect__how">
              <span>{words.how.split('{connector}').map((part, index) => <Fragment key={part}>{index > 0 && <a href={CONNECTORS} target="_blank" rel="noreferrer">{W.connector}</a>}{part}</Fragment>)}</span>
              {made && <span className="spin" role="status" aria-label={W.waiting} />}
            </p>
          </>
        )}
        <div className="connect__leaves">
          <LeaveRow tone="local" icon={PlusIcon} label={W.order} limit={W.most} isOn={leave.mayOrder} onChange={change('mayOrder')} />
          {deep?.enabled && <LeaveRow tone="deep" icon={IndexIcon} label={W.deep} limit={memberFill(W.cost, { limit: moneyLeft(deep.limit) })} isOn={leave.mayLookBeyond} onChange={change('mayLookBeyond')} />}
        </div>
        <GlassDialogFooter>
          {isIn ? <GlassDialogClose variant="solid" className="dialog-main">{W.done}</GlassDialogClose> : (
            <>
              <GlassDialogClose>{made ? W.done : MB.common.cancel}</GlassDialogClose>
              <GlassDialogClose variant="solid" className="connect__copy dialog-main" onClick={() => { stays.current = true; void copy() }}>{isCopied ? <CheckIcon /> : <CopyIcon />}{isCopied ? W.copied : words.copy}</GlassDialogClose>
            </>
          )}
        </GlassDialogFooter>
      </GlassDialogContent>
    </GlassDialog>
  )
}

function AgentRow({ agent, hasDeep, onRemove }: { agent: Agent; hasDeep: boolean; onRemove: () => void }) {
  const { id, mayLookBeyond, mayOrder, lastUsedAt } = agent
  const name = agentName(agent)
  const isFar = hasDeep && mayLookBeyond
  const change = (leave: Partial<Leave>) => void allow(id, leave).catch(sayWhy)
  return (
    <li className="row agent">
      <span className="agent__who">
        <span className="row__label">{name}</span>
        {mayOrder && <span className="agent__leave" title={W.order}><SourceOrb tone="local" icon={PlusIcon} /><span className="visually-hidden">{W.order}</span></span>}
        {isFar && <span className="agent__leave" title={W.deep}><SourceOrb tone="deep" icon={IndexIcon} /><span className="visually-hidden">{W.deep}</span></span>}
      </span>
      <span className="agent__end">
        <span className="row__value">{lastUsedAt ? <Stamp at={Date.parse(lastUsedAt)} /> : W.unused}</span>
        <MoreMenu label={memberFill(W.more, { name })} entries={[{ label: mayOrder ? W.orderOff : W.orderOn, onSelect: () => change({ mayOrder: !mayOrder }) }, hasDeep && { label: isFar ? W.deepOff : W.deepOn, onSelect: () => change({ mayLookBeyond: !mayLookBeyond }) }, '-', { label: MB.common.remove, onSelect: onRemove, destructive: true }]} />
      </span>
    </li>
  )
}

export function AgentsPanel({ viewerId }: { viewerId: number | null }) {
  const [isConnecting, setConnecting] = useState(false)
  const [leaving, setLeaving] = useState<Agent | null>(null)
  const hasDeep = useStore((s) => s.deepIndex?.enabled === true)
  const agents = useAgents(viewerId, false)
  const remove = async ({ id }: Agent) => { await removeAgent(id).catch(sayWhy) }
  return (
    <>
      <Panel id="agents" title={W.title} actions={<GlassButton size="md" onClick={() => setConnecting(true)}>{W.connect}</GlassButton>}>
        {!!agents?.length && <ul className="rows agents">{agents.map((agent) => <AgentRow key={agent.id} agent={agent} hasDeep={hasDeep} onRemove={() => setLeaving(agent)} />)}</ul>}
      </Panel>
      {isConnecting && <ConnectDialog viewerId={viewerId} onClose={() => setConnecting(false)} />}
      {leaving && <ConfirmDialog title={memberFill(W.removeTitle, { name: agentName(leaving) })} text={W.removeText} confirm={MB.common.remove} onConfirm={() => remove(leaving)} onClose={() => setLeaving(null)} />}
    </>
  )
}
