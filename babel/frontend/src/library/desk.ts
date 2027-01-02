import { useEffect, useSyncExternalStore } from 'react'
import { current, lookNow, send } from '@/proto/store'
import { isOnTheWay, isWork, withOrders, type Agent, type Answer, type Leave, type OrderTold } from './agent-desk'

type Desk = { answers: readonly Answer[] | null; agents: readonly Agent[] | null; isHeard: boolean }

const BASE = '/api/v2/desk'
const LOOK_MS = 12_000
const COMING_MS = 2_500
const WAIT_MS = 1_500
const BARE: Desk = { answers: null, agents: null, isHeard: false }

let owner: number | null = null
let desk = BARE
const listeners = new Set<() => void>()

function set(patch: Partial<Desk>) {
  desk = { ...desk, ...patch }
  listeners.forEach((listener) => listener())
}

function belongTo(viewerId: number | null) {
  if (owner === viewerId) return
  owner = viewerId
  desk = BARE
}

const ask = <T,>(path: string, method = 'GET', body?: object) => send(`${BASE}/${path}`, method, body, { 'X-Library-Account': String(current().viewerId) }) as Promise<T>

async function look<K extends 'answers' | 'agents'>(what: K) {
  const asker = owner
  try {
    const answer = await ask<Pick<Desk, K> & { isHeard?: boolean }>(what)
    if (asker === owner) set({ [what]: answer[what], ...(answer.isHeard !== undefined && { isHeard: answer.isHeard }) })
  } catch { }
}

export const lookAtAnswers = () => look('answers')
export const lookAtAgents = () => look('agents')

function useDesk(viewerId: number | null, look: () => Promise<void>, every: number | null): Desk {
  belongTo(viewerId)
  const shown = useSyncExternalStore((listener) => { listeners.add(listener); return () => { listeners.delete(listener) } }, () => desk)
  useEffect(() => {
    if (viewerId === null) return
    const turn = () => { if (!document.hidden) void look() }
    turn()
    document.addEventListener('visibilitychange', turn)
    return () => document.removeEventListener('visibilitychange', turn)
  }, [viewerId, look])
  useEffect(() => {
    if (viewerId === null || every === null) return
    const timer = window.setInterval(() => { if (!document.hidden) void look() }, every)
    return () => clearInterval(timer)
  }, [viewerId, look, every])
  return shown
}

const worksOf = (answers: Desk['answers']) => answers?.flatMap(({ finds }) => finds.filter(isWork)) ?? []
const isAnyComing = () => worksOf(desk.answers).some(isOnTheWay)
const arrived = () => worksOf(desk.answers).filter(({ state }) => state === 'here').length

async function lookAtOrders() {
  const asker = owner
  try {
    const { orders } = await ask<{ orders: Record<string, OrderTold> }>('orders')
    if (asker !== owner || !desk.answers) return
    const before = arrived()
    set({ answers: withOrders(desk.answers, orders) })
    if (arrived() > before) void lookNow()
  } catch { }
}

export function useAnswers(viewerId: number | null): Desk['answers'] {
  const { answers } = useDesk(viewerId, lookAtAnswers, desk.isHeard ? LOOK_MS : null)
  const isComing = isAnyComing()
  useEffect(() => {
    if (!isComing) return
    const timer = window.setInterval(() => { if (!document.hidden) void lookAtOrders() }, COMING_MS)
    return () => clearInterval(timer)
  }, [isComing])
  return answers
}

async function changeOrder(work: string, method: 'POST' | 'DELETE', next: OrderTold) {
  const before = desk.answers
  if (before) set({ answers: withOrders(before, { [work]: next }) })
  try { await ask(`orders/${work}`, method) } finally { await lookAtOrders() }
}

export const orderWork = (work: string) => changeOrder(work, 'POST', { state: 'waits' })
export const cancelOrder = (work: string) => changeOrder(work, 'DELETE', {})
export const useAgents = (viewerId: number | null, isWaiting: boolean) => useDesk(viewerId, lookAtAgents, isWaiting ? WAIT_MS : null).agents

export const markSeen = () => void ask('answers', 'POST', {}).catch(() => {})

export async function removeAnswer(id: string) {
  const before = desk.answers
  set({ answers: before?.filter((answer) => answer.id !== id) ?? null })
  try { await ask(`answers/${id}`, 'DELETE') } catch (failure) {
    set({ answers: before })
    throw failure
  }
}

export async function connectAgent(name: string, leave: Leave): Promise<{ id: string; key: string }> {
  const made = await ask<{ id: string; key: string }>('agents', 'POST', { name, ...leave })
  void lookAtAgents()
  return made
}

export async function allow(id: string, leave: Partial<Leave>) {
  set({ agents: desk.agents?.map((agent) => (agent.id === id ? { ...agent, ...leave } : agent)) ?? null })
  try { await ask(`agents/${id}`, 'PATCH', leave) } finally { await lookAtAgents() }
}

export async function removeAgent(id: string) {
  try { await ask(`agents/${id}`, 'DELETE') } finally { await lookAtAgents() }
}
