export class Stalled extends Error {}

export const wait = (ms) => new Promise((done) => setTimeout(done, ms))

export async function within(ms, who, job) {
  let timer
  const late = new Promise((_, failed) => { timer = setTimeout(() => failed(new Stalled(`${who} did not answer in ${ms / 1000} s`)), ms) })
  try { return await Promise.race([job, late]) } finally { clearTimeout(timer) }
}

export async function until(what, look, { ms, every, describe }) {
  const end = Date.now() + ms
  let last = null
  while (Date.now() < end) {
    try { last = await look(); if (last) return last } catch (failure) {
      if (failure instanceof Stalled) throw new Stalled(`${what}: ${failure.message}`)
      last = failure.message
    }
    await wait(every)
  }
  const late = `${what} did not happen in ${ms / 1000} s (${JSON.stringify(last)})`
  let more
  try { more = await describe() } catch (failure) {
    if (failure instanceof Stalled) throw new Stalled(`${late}, and ${failure.message}`)
    more = failure.message
  }
  throw new Error(`${late}. ${more}`)
}

export function report(print = console.log) {
  const counts = { number: 0, failures: 0 }
  const tell = (name, wrong) => {
    counts.number += 1
    if (wrong.length) counts.failures += 1
    print(wrong.length ? `not ok ${counts.number} - ${name}: ${wrong.slice(0, 6).join('; ')}` : `ok ${counts.number} - ${name}`)
  }
  const check = async (name, job) => {
    const before = counts.failures
    try { tell(name, (await job()).flat()) } catch (failure) {
      tell(name, [failure.message])
      if (failure instanceof Stalled) throw failure
    }
    return counts.failures === before
  }
  const run = async (steps) => {
    try { for (const step of steps) await step() } catch (failure) {
      if (failure instanceof Stalled) print(`# stopped before the end, because a page or Chrome stalled: ${failure.message}`)
      if (!(failure instanceof Stalled) || !counts.failures) tell('the check', [failure.message])
    }
  }
  return { counts, tell, check, run }
}
