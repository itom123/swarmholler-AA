import * as kit from '@/components/liquid-glass/engine'
import { frameToLine } from './glass-line'

export * from '@/components/liquid-glass/engine'

const { VERTEX, FRAGMENT, MIX } = kit as unknown as Record<'VERTEX' | 'FRAGMENT' | 'MIX', string>
const CONTEXT: WebGLContextAttributes = { alpha: true, premultipliedAlpha: true, antialias: false, depth: false, stencil: false }
const LOOK_AGAIN_MS = 30

type Compiled = { gl: WebGL2RenderingContext; canvas: HTMLCanvasElement; program: WebGLProgram }

kit.COHESION.on = false

let ready = false
let compiled: Compiled | null = null

export const glassReady = () => ready

const opened = new Map<kit.GlassEngine, Set<kit.GlassView>>()

function engineOfKit() {
  const made = compiled
  compiled = null
  if (!made || made.gl.isContextLost()) return kit.getGlassEngine()
  const { gl, canvas, program } = made
  const instead = { createProgram: () => program, attachShader: () => {}, linkProgram: () => { giveBack() } }
  const giveBack = () => { for (const name of Object.keys(instead)) Reflect.deleteProperty(gl, name) }
  Object.assign(gl, instead)
  document.createElement = () => {
    Reflect.deleteProperty(document, 'createElement')
    return canvas
  }
  try { return kit.getGlassEngine() } finally {
    Reflect.deleteProperty(document, 'createElement')
    giveBack()
  }
}

export function getGlassEngine() {
  const engine = ready ? engineOfKit() : null
  if (!engine || opened.has(engine)) return engine
  const views = new Set<kit.GlassView>()
  opened.set(engine, views)
  const { add, remove } = engine
  engine.add = (view) => {
    const { lens } = view
    view.lens = (refresh) => frameToLine(lens(refresh))
    views.add(view)
    add(view)
  }
  engine.remove = (view) => {
    views.delete(view)
    remove(view)
  }
  return engine
}

export function lookAgain() {
  for (const [engine, views] of opened) {
    for (const view of views) {
      view.near = []
      view.dirty = true
    }
    engine.wake()
  }
}

export function followThePage() {
  const watch = new MutationObserver(lookAgain)
  watch.observe(document.documentElement, { attributeFilter: ['data-theme', 'data-reading'] })
  watch.observe(document.body, { attributeFilter: ['data-theme', 'data-away'], subtree: true })
}

function compileAhead(): Promise<Compiled | null> {
  const canvas = document.createElement('canvas')
  const gl = canvas.getContext('webgl2', CONTEXT)
  const parallel = gl?.getExtension('KHR_parallel_shader_compile')
  if (!gl || !parallel) return Promise.resolve(null)
  const shader = (type: number, source: string) => {
    const made = gl.createShader(type)!
    gl.shaderSource(made, source)
    gl.compileShader(made)
    return made
  }
  const vertex = shader(gl.VERTEX_SHADER, VERTEX)
  const programs = [FRAGMENT, MIX].map((source, index) => {
    const program = gl.createProgram()
    gl.attachShader(program, vertex)
    gl.attachShader(program, shader(gl.FRAGMENT_SHADER, source))
    if (index) gl.bindAttribLocation(program, 0, 'a')
    gl.linkProgram(program)
    return program
  })
  const done = () => programs.every((program) => gl.getProgramParameter(program, parallel.COMPLETION_STATUS_KHR))
  return new Promise((resolve) => {
    const look = () => {
      if (gl.isContextLost()) resolve(null)
      else if (done()) resolve({ gl, canvas, program: programs[0] })
      else setTimeout(look, LOOK_AGAIN_MS)
    }
    look()
  })
}

export const glassStarted: Promise<void> = compileAhead().catch(() => null).then((made) => {
  compiled = made
  ready = true
})
