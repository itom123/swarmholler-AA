import * as THREE from 'three'
import { COMMON, lightUniforms } from '../js/bookmats.js'
import { DIM, LIGHTS } from '../js/lighting.js'
import { READ_PITCH } from '../js/reader-common.js'
import { OPEN, roomLight, ROOM_LIGHT_GLSL } from '../js/roomlight.js'
import { lend } from './realm.js'
import { groundOf, near, PICTURE, shareOf, standOf } from './table.js'

const LEAST = 0.2
const SHARE = 0.34
const GLIDE = 6
const CLOCK_MS = 500
const RAD = Math.PI / 180
const SHADOW = { dark: 0.55, down: 0.16 }
const RISE = { above: 34, over: 1.5 }
const SLIDERS = ['brightness', 'warmth', 'time', 'liveliness']

const paper = () => new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.ShaderMaterial({
  uniforms: { ...roomLight, ...OPEN, least: { value: LEAST }, gain: { value: 1 }, share: { value: 1 }, under: { value: [new THREE.Vector4(), new THREE.Vector4()] } },
  vertexShader: 'varying vec3 at;\nvoid main() { vec4 here = modelMatrix * vec4(position, 1.0); at = here.xyz; gl_Position = projectionMatrix * viewMatrix * here; }',
  fragmentShader: `varying vec3 at;
uniform float least;
uniform float gain;
uniform float share;
uniform vec4 under[2];
${COMMON}
${ROOM_LIGHT_GLSL}
float shade(vec4 lamp) {
  float far = length((at.xy - lamp.xy) * vec2(1.0, 1.06)) / max(lamp.z, 1e-3);
  return 1.0 - lamp.w * (1.0 - smoothstep(0.86, 1.34, far));
}
void main() {
  vec2 gate;
  vec3 glint;
  vec3 up = vec3(0.0, 0.0, 1.0);
  vec3 light = roomLightAt(at, up, up, normalize(cameraPosition - at), 0.9, gate, glint);
  vec3 seen = folioOut(folioReach(folioAdapt(light), least) * shade(under[0]) * shade(under[1]) * gain);
  gl_FragColor = vec4(mix(vec3(1.0), seen, share), 1.0);
}`,
  depthTest: false,
  depthWrite: false,
}))

function pour(from, to, share = 1) {
  const [width, height] = [from.width, from.height].map((size) => Math.max(1, Math.round(size * share)))
  if (to.width !== width || to.height !== height) Object.assign(to, { width, height })
  const pen = to.getContext('2d')
  pen.globalCompositeOperation = 'copy'
  pen.drawImage(from, 0, from.height - height, width, height, 0, 0, width, height)
}

export function connect(app, host) {
  const { lighting, lamps } = app
  const before = app.draw.bind(app)
  const light = paper()
  const [lit, lampsOnly] = [new THREE.Scene(), new THREE.Scene()]
  const middle = new THREE.Vector3()
  const colour = new THREE.Color()
  const frame = { s: 1, M: new THREE.Matrix4(), draw: new THREE.Matrix4(), stand: new THREE.Vector3(0, -Math.sin(READ_PITCH), Math.cos(READ_PITCH)), center: new THREE.Vector3(), at: new THREE.Vector3() }
  const feet = new Map()
  const leant = new THREE.Matrix4()
  let view = null
  let clock = 0
  let told = ''
  let hadLamps = true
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
    const to = standOf(lamp, side, { ...frame, ...view.room() })
    const from = feet.get(lamp.id)
    const time = performance.now()
    const share = from && from.side === side ? 1 - Math.exp((-GLIDE * Math.min(100, time - from.time)) / 1000) : 1
    const now = { side, time, x: share < 1 ? from.x + (to.x - from.x) * share : to.x, y: share < 1 ? from.y + (to.y - from.y) * share : to.y }
    if (share < 1 && Math.hypot(to.x - now.x, to.y - now.y) > 0.02) {
      lighting.dayMoved = true
      app.invalidate()
    }
    feet.set(lamp.id, now)
    frame.draw.makeTranslation(now.x, now.y, 0).premultiply(frame.M).multiply(leant.makeRotationX(READ_PITCH)).multiply(leant.makeScale(PICTURE, PICTURE, PICTURE)).multiply(leant.makeTranslation(-now.x, -now.y, 0))
    return frame.at.set(now.x, now.y, 0)
  }

  const table = { isOpen: true, phase: 'reading', lampFrame: () => Object.assign(frame, lay()) }
  const stage = { stale: false }
  const invalidate = () => app.invalidate()
  const toast = (text) => host.say?.(text)
  const ui = Object.create(app.ui, { toast: { value: toast } })
  const stood = Object.create(app, { reader: { value: table }, shelf: { value: table }, stage: { value: stage }, ui: { value: ui }, invalidate: { value: invalidate } })

  let isVeiled = false
  const isPlain = () => !lighting.active.length && lighting.daylight >= 1 && !lighting.gloom
  const draw = () => {
    const { renderer, camera, canvas } = app
    const { material } = light
    lay()
    lighting.beforeRender(renderer)
    lamps.update()
    const gain = lighting.dark ? lightUniforms.nightK.value : 1
    material.uniforms.gain.value = gain
    material.uniforms.share.value = shareOf(lighting)
    const standing = lighting.active.filter(({ cone, far, foot }) => foot && !cone && !far)
    material.uniforms.under.value.forEach((spot, k) => {
      const lamp = standing[k]
      const foot = lamp && feet.get(lamp.id)
      if (!foot) return spot.set(0, 0, 0, 0)
      const wide = lamp.foot * PICTURE * frame.s
      spot.set(middle.x + foot.x * frame.s, middle.y + foot.y * frame.s - SHADOW.down * wide, wide, SHADOW.dark * lamp.there)
    })
    const ratio = renderer.getPixelRatio()
    const [wide, high] = [canvas.width, canvas.height].map((size) => Math.round(size * SHARE) / ratio)
    renderer.setClearColor(0xffffff, 1)
    renderer.setViewport(0, 0, wide, high)
    renderer.render(lit, camera)
    renderer.setViewport(0, 0, app.width, app.height)
    pour(canvas, view.light, SHARE)
    const hasLamps = lamps.group.children.some(({ visible }) => visible)
    renderer.setClearColor(0x000000, 0)
    if (hasLamps || hadLamps) {
      renderer.render(lampsOnly, camera)
      pour(canvas, view.lamps)
    }
    hadLamps = hasLamps
    const { r, g, b } = app.palette.paint
    const lamp = Math.max(0, ...lighting.active.map((one) => (one.day ? 0 : one.dim)))
    isVeiled = !isPlain()
    view.shown(isVeiled, `#${colour.setRGB(...groundOf([r, g, b], { gain, lamp })).getHexString()}`)
  }
  app.draw = () => (view ? draw() : before())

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
      view = next
      feet.clear()
      hadLamps = true
      lighting.app = stood
      lighting.at = 1
      lighting.dayMoved = true
      lampsOnly.add(lamps.group)
      clearInterval(clock)
      clock = setInterval(watch, CLOCK_MS)
      told = ''
      tell()
      app.invalidate()
    },
    close() {
      if (!view) return
      lend(false)
      view = null
      clearInterval(clock)
      lighting.app = app
      lighting.at = app.reader.isOpen ? 1 : 0
      lighting.dayMoved = true
      app.scene.add(lamps.group)
      app.invalidate()
    },
    turn(step) {
      if (!view) return
      lighting.pagesRead += 1
      lighting.gust(step, 0.6)
    },
    moved: () => { if (view) { lighting.dayMoved = true; app.invalidate() } },
    isOpen: () => view !== null,
  }
}
