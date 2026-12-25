import * as kit from '@/components/liquid-glass/engine'

export * from '@/components/liquid-glass/engine'

const { VERTEX, FRAGMENT, MIX } = kit as unknown as Record<'VERTEX' | 'FRAGMENT' | 'MIX', string>
const CONTEXT: WebGLContextAttributes = { alpha: true, premultipliedAlpha: true, antialias: false, depth: false, stencil: false }
const LOOK_AGAIN_MS = 30

kit.COHESION.on = false

let ready = false

export const glassReady = () => ready
export const getGlassEngine = () => (ready ? kit.getGlassEngine() : null)

function compileAhead(): Promise<void> {
  const gl = document.createElement('canvas').getContext('webgl2', CONTEXT)
  const parallel = gl?.getExtension('KHR_parallel_shader_compile')
  if (!gl || !parallel) return Promise.resolve()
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
  const done = () => gl.isContextLost() || programs.every((program) => gl.getProgramParameter(program, parallel.COMPLETION_STATUS_KHR))
  return new Promise((resolve) => {
    const look = () => { if (done()) resolve(); else setTimeout(look, LOOK_AGAIN_MS) }
    look()
  })
}

export const glassStarted: Promise<void> = compileAhead().catch(() => {}).then(() => { ready = true })
