import { chooseLook } from '../js/textures.js'
import { hold, wait } from './realm.js'

const LOOK_AGAIN_MS = 12
const SAMPLE = { id: 'sample', title: '·', author: '', pages: 240, aspect: 0.66, spread: 0, bookmarks: [], look: chooseLook('sample', '·', null) }

const whole = (object) => (Array.isArray(object.material) && !object.material.every(Boolean) ? Object.create(object, { material: { value: object.material.filter(Boolean) } }) : object)
const seen = (scene) => ({ traverse: (job) => scene.traverseVisible((object) => job(whole(object))), traverseVisible: () => {} })

function compileOnly(app) {
  const { renderer, stage } = app
  const { render } = renderer
  renderer.render = (scene, camera) => renderer.compile(seen(scene), camera, scene)
  try {
    stage.stale = true
    app.draw()
  } finally {
    renderer.render = render
    stage.stale = true
    app.invalidate()
  }
}

export function rehearse(app) {
  const { shelf, stage } = app
  const sample = app.metas.length ? null : shelf.buildEntry(SAMPLE)
  if (sample) shelf.ensureCover(sample)
  const { visible } = stage.mesh
  stage.mesh.visible = false
  try { compileOnly(app) } finally { stage.mesh.visible = visible }
  return () => { if (sample) shelf.disposeEntry(sample) }
}

export async function drawable(app) {
  const release = hold()
  try {
    compileOnly(app)
    while (!app.renderer.info.programs.every((program) => program.isReady())) await wait(LOOK_AGAIN_MS)
  } finally {
    release()
  }
}
