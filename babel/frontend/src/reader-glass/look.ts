export type Group = { at: HTMLElement; kind: string; chosen: string | null; from: string | null; upright: boolean; isShown: boolean }
export type Choice = { at: HTMLElement; around: HTMLElement; group: string; isAlone: boolean }
export type Look = ReturnType<typeof lookAround>

const BARS = ['finder', 'tray', 'picked', 'toast']
const BUTTONS = ['bar-name', 'flag-tip', 'tray-mini']
const SOLID = '.btn, .more:not(.back), #panel-close, #panel-tools .ib, #lp-dark, .ib[data-lines], .ib[data-clock], .ib[data-reset], .ib[data-add], .ib[data-act="create"], .ib[data-act="pe-reset"], .ib[data-act="copy-notes"]'
const PICTURES = ':is(#lp-lights, #lp-wall, #lp-board, .inks, .leads, .cloths, .kinds, .papers, .styles, .covers, .faces) > :is([aria-checked="true"], [aria-pressed="true"]), .thumbs .here'
const FRAMED = '.pg, .pic, canvas, i'
const LIT = '.ib[id]:is([aria-pressed="true"], [aria-expanded="true"]):not(#rb-bookmark, #rb-tablet, #rb-translate)'

const all = <T extends HTMLElement>(selector: string, within: ParentNode = document) => [...within.querySelectorAll<T>(selector)]
const byId = (ids: string[]) => ids.map((id) => document.getElementById(id)).filter((el) => el !== null)
const isTrue = (el: Element, name: string) => el.getAttribute(name) === 'true'

export const optionsOf = (group: HTMLElement) => all('[role="radio"], [role="tab"]', group)
export const keyOf = (option: HTMLElement) => JSON.stringify({ ...option.dataset })

const ids = new WeakMap<Element, number>()
let nextId = 0

export function idOf(el: Element): number {
  const id = ids.get(el) ?? (nextId += 1)
  ids.set(el, id)
  return id
}

const kindOf = (group: HTMLElement) => optionsOf(group).map((option) => Object.keys(option.dataset).join()).join()

let before: Group[] = []

function groups(): Group[] {
  const gone = before.filter(({ at, isShown }) => isShown && !at.isConnected)
  const known = new Map(before.map((group) => [group.at, group]))
  before = all('.seg, #ap-group, #ap-order').map((at) => {
    const kind = kindOf(at)
    const chosen = optionsOf(at).find((option) => isTrue(option, 'aria-checked') || isTrue(option, 'aria-selected'))
    const from = known.has(at) ? known.get(at)!.from : gone.find((group) => group.kind === kind)?.chosen ?? null
    return { at, kind, chosen: chosen ? keyOf(chosen) : null, from, upright: at.classList.contains('menu'), isShown: at.offsetWidth > 0 }
  })
  return before
}

function choices(): Choice[] {
  return all(PICTURES).map((at) => {
    const group = at.parentElement!
    const isAlone = group.id === 'lp-lights'
    const around = at.matches('.pic, .dot, .covers > *, .faces > *') ? at : at.querySelector<HTMLElement>(FRAMED) ?? at
    return { at, around, isAlone, group: `${group.closest('[id]')?.id} ${group.className} ${group.getAttribute('aria-label')}` }
  })
}

export function lookAround() {
  return {
    switches: all('.switch').map((at) => ({ at, on: isTrue(at, 'aria-checked'), off: at.matches(':disabled') })),
    ticks: all(':is(.selecting, .checks) .tick').map((at) => ({ at, on: at.parentElement!.querySelector('input')?.checked ?? !!at.closest('.picked') })),
    sliders: all<HTMLInputElement>('input[type="range"]'),
    groups: groups(),
    choices: choices(),
    bars: [...all('#bar > .cap'), ...byId(BARS)],
    pills: [...all('#bar > .cap'), ...all('.tray-more')].map((at) => ({ at, lit: all(LIT, at).map(({ id }) => id).join(' ') })),
    buttons: byId(BUTTONS),
    solid: all(SOLID),
  }
}
