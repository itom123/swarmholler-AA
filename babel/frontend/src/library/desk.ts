import { useEffect, useSyncExternalStore } from 'react'
import { current, send } from '@/proto/store'
import type { Agent, Answer } from './agent-desk'

type Desk = { answers: readonly Answer[] | null; agents: readonly Agent[] | null; isHeard: boolean }

const BASE = '/api/v2/desk'
const LOOK_MS = 12_000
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

export const useAnswers = (viewerId: number | null) => useDesk(viewerId, lookAtAnswers, desk.isHeard ? LOOK_MS : null).answers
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

export async function connectAgent(name: string, mayLookBeyond: boolean): Promise<{ id: string; key: string }> {
  const made = await ask<{ id: string; key: string }>('agents', 'POST', { name, mayLookBeyond })
  void lookAtAgents()
  return made
}

export async function allowBeyond(id: string, mayLookBeyond: boolean) {
  set({ agents: desk.agents?.map((agent) => (agent.id === id ? { ...agent, mayLookBeyond } : agent)) ?? null })
  try { await ask(`agents/${id}`, 'PATCH', { mayLookBeyond }) } finally { await lookAtAgents() }
}

export async function removeAgent(id: string) {
  try { await ask(`agents/${id}`, 'DELETE') } finally { await lookAtAgents() }
}
