const BUDGET_MS = 9
let jobs: (() => void)[] = []
let isDue = false

function work() {
  const began = performance.now()
  while (jobs.length && performance.now() - began < BUDGET_MS) jobs.shift()!()
  if (jobs.length) requestAnimationFrame(work)
  else isDue = false
}

export function paintSoon(job: () => void): () => void {
  let isOver = false
  jobs.push(() => { if (!isOver) job() })
  if (!isDue) {
    isDue = true
    requestAnimationFrame(work)
  }
  return () => { isOver = true }
}
