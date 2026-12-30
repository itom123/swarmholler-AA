import * as THREE from 'three'
import { COMMON, lightUniforms } from '../js/bookmats.js'
import { DIM, LIGHTS } from '../js/lighting.js'
import { OPEN, roomLight, ROOM_LIGHT_GLSL } from '../js/roomlight.js'
import { lend } from './realm.js'
import { groundOf, near, shareOf, standOf } from './table.js'

const LEAST = 0.2
const FINE = 0.4
const CLOCK_MS = 500
const CALM_RATE = 20
const RAD = Math.PI / 180
const RISE = { above: 34, over: 1.5 }
const SLIDERS = ['brightness', 'warmth', 'time', 'liveliness']

const paper = () => new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.ShaderMaterial({
  uniforms: { ...roomLight, ...OPEN, least: { value: LEAST }, gain: { value: 1 }, share: { value: 1 } },
  vertexShader: 'varying vec3 at;\nvoid main() { vec4 here = modelMatrix * vec4(position, 1.0); at = here.xyz; gl_Position = projectionMatrix * viewMatrix * here; }',
  fragmentShader: `varying vec3 at;
uniform float least;
uniform float gain;
uniform float share;
${COMMON}
${ROOM_LIGHT_GLSL}
void main() {
  vec2 gate;
  vec3 glint;
  vec3 up = vec3(0.0, 0.0, 1.0);
  vec3 light = roomLightAt(at, up, up, normalize(cameraPosition - at), 0.9, gate, glint);
  vec3 seen = folioOut(folioReach(folioAdapt(light), least) * gain);
  gl_FragColor = vec4(mix(vec3(1.0), seen, share), 1.0);
}`,
  depthTest: false,
  depthWrite: false,
}))

function pour(from, to) {
  const { width, height } = from
  if (to.width !== width || to.height !== height) Object.assign(to, { width, height })
  const pen = to.getContext('2d')
  pen.globalCompositeOperation = 'copy'
  pen.drawImage(from, 0, 0)
}

export function connect(app, host) {
  const { lighting } = app
  const before = app.draw.bind(app)
  const light = paper()
  const lit = new THREE.Scene()
  const middle = new THREE.Vector3()
  const colour = new THREE.Color()
  const frame = { s: 1, M: new THREE.Matrix4(), stand: new THREE.Vector3(0, 0, 1), center: new THREE.Vector3(), at: new THREE.Vector3() }
  let view = null
  let clock = 0
  const isTouch = matchMedia('(pointer: coarse)').matches
  let told = ''
  light.frustumCulled = false
  lit.add(light)

  const lay = () => {
    const { camera, width, height } = app
    const { cm, half } = near(width, height)
    const high = (2 * Math.tan((camera.fov * RAD) / 2) * camera.position.z) / camera.zoom
    middle.set(camera.position.x, camera.position.y, 0)
    frame.s = high / (2 * half.y)
    frame.M.makeScale(frame.s, frame.s, frame.s).setPosition(middle)
    light.position.copy(middle)
    light.scale.set((high * width) / height, high, 1)
    return { cm, half }
  }

  frame.rise = (lamp) => (lamp.cone ? RISE.above : lamp.rise + RISE.over)
  frame.aim = (lamp, side, out) => out.set(-5 * side, -0.62 * frame.half.y, -RISE.above).normalize()
  frame.foot = (lamp, side) => {
    const { x, y } = standOf(lamp, side, frame)
    return frame.at.set(x, y, 0)
  }

  const table = { isOpen: true, phase: 'reading', lampFrame: () => Object.assign(frame, lay()) }
  const stage = { stale: false }
  const invalidate = () => app.invalidate()
  const toast = (text) => host.say?.(text)
  const ui = Object.create(app.ui, { toast: { value: toast } })
  const stood = Object.create(app, { reader: { value: table }, shelf: { value: table }, stage: { value: stage }, ui: { value: ui }, invalidate: { value: invalidate } })

  let isVeiled = false
  let shown = ''
  const isPlain = () => !lighting.active.length && lighting.daylight >= 1 && !lighting.gloom
  const draw = () => {
    const { renderer, camera, canvas } = app
    const { material } = light
    if (renderer.getPixelRatio() !== FINE) {
      renderer.setPixelRatio(FINE)
      renderer.setSize(app.width, app.height, false)
    }
    if (isTouch) app.lightRate = Math.min(app.lightRate, CALM_RATE)
    lay()
    lighting.beforeRender(renderer)
    const gain = lighting.dark ? lightUniforms.nightK.value : 1
    material.uniforms.gain.value = gain
    material.uniforms.share.value = shareOf(lighting)
    renderer.setClearColor(0xffffff, 1)
    renderer.render(lit, camera)
    renderer.setClearColor(0x000000, 0)
    pour(canvas, view.light)
    const { r, g, b } = app.palette.paint
    const lamp = Math.max(0, ...lighting.active.map((one) => (one.day ? 0 : one.dim)))
    isVeiled = !isPlain()
    const ground = `#${colour.setRGB(...groundOf([r, g, b], { gain, lamp })).getHexString()}`
    const now = `${isVeiled} ${ground}`
    if (now !== shown) view.shown(isVeiled, ground)
    shown = now
  }
  app.draw = () => (view ? draw() : before())
  app.isElsewhere = () => view !== null

  const lampNow = () => {
    if (lighting.isOn(lighting.choice)) return lighting.choice
    return lighting.room ?? (lighting.candleLit ? 'candle' : null)
  }

  const state = () => {
    const id = lampNow()
    const kind = LIGHTS[id]
    const held = id && lighting.settings(id)
    const time = new Date()
    return {
      on: Object.keys(LIGHTS).filter((name) => lighting.isOn(name)),
      lamp: id,
      rows: id ? Object.fromEntries(SLIDERS.filter((name) => kind[name]).map((name) => [name, [kind[name][0], kind[name][1], name === 'time' && held.clock ? time.getHours() + time.getMinutes() / 60 : held[name]]])) : {},
      clock: !!held?.clock,
      side: id ? lighting.sideOf(id) : 0,
      minutes: app.ui.minutes,
      left: lighting.candleLit ? Math.ceil(lighting.candleLit.remaining) : null,
      day: [...DIM, lighting.daylight],
      dark: lighting.dark,
      wall: app.theme === 'dark' ? 'dark' : 'light',
    }
  }

  const tell = () => {
    const now = state()
    const text = JSON.stringify(now)
    if (text === told) return
    told = text
    host.lights?.(now)
  }

  const watch = () => {
    tell()
    if (isVeiled === isPlain()) app.invalidate()
  }

  const change = (act) => (...given) => {
    act(...given)
    app.ui.syncLight(lighting)
    app.invalidate()
    tell()
  }

  const kindle = (id) => {
    if (!lighting.candleLit) lighting.lightCandle(app.ui.minutes)
    lighting.setChoice(id)
  }

  return {
    lights: {
      tell: () => { told = ''; tell() },
      tap: change((id) => {
        const isOut = lighting.isOn(id) && lampNow() === id
        lighting.setChoice(id)
        if (!LIGHTS[id].timer) lighting.toggle(id, !isOut)
        else if (isOut) lighting.snuffCandle()
        else kindle(id)
      }),
      set: change((name, value) => { if (name === 'day') lighting.daylight = value; else if (lampNow()) lighting.set(lampNow(), name, value) }),
      burn: change((minutes) => { app.ui.minutes = minutes; lighting.lightCandle(minutes) }),
      more: change((minutes) => lighting.addCandleTime(minutes)),
      dark: change((on) => { lighting.dark = on }),
      wall: change((name) => app.setWall(name)),
    },
    open(next) {
      lend(true)
      document.body.toggleAttribute('data-elsewhere', true)
      view = next
      shown = ''
      lighting.app = stood
      lighting.at = 1
      lighting.dayMoved = true
      clearInterval(clock)
      clock = setInterval(watch, CLOCK_MS)
      told = ''
      tell()
      app.invalidate()
    },
    close() {
      if (!view) return
      lend(false)
      document.body.removeAttribute('data-elsewhere')
      view = null
      clearInterval(clock)
      lighting.app = app
      lighting.at = app.reader.isOpen ? 1 : 0
      lighting.dayMoved = true
      app.resize()
      app.invalidate()
    },
    turn(step) {
      if (!view) return
      lighting.pagesRead += 1
      lighting.gust(step, 0.6)
    },
    isOpen: () => view !== null,
  }
}
