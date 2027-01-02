import { host, isShown, prepared, show, wait } from './realm.js'
import { nameIt } from '../js/icons.js'
import { WALLS } from '../js/palette.js'
import { DAY, roomLight } from '../js/roomlight.js'
import { connect as offerBookmarks } from './bookmark.js'
import { connect as lookBeyond } from './beyond.js'
import * as books from './books.js'
import { connect as lightTheDesk } from './desk.js'
import { connect as offerForms } from './change.js'
import { connect as lookInYourBooks } from './own.js'
import { connect as frameThePrint } from './frame.js'
import { keepKeys } from './keys.js'
import { connect as showTheFringe } from './fringe.js'
import { connect as lookAtEdges } from './glance.js'
import { connect as keepStacksLevel } from './level.js'
import { followLight } from './light.js'
import { connect as followLinks } from './links.js'
import { markInOurs } from './marks.js'
import { putOnJackets } from './jacket.js'
import { holdTheNib } from './nib.js'
import { connect as keepPace } from './pace.js'
import './painter.js'
import { keepToOurs } from './parts.js'
import { steadyThePen } from './pen.js'
import * as place from './place.js'
import { connect as offerQuotes } from './quote.js'
import { connect as followTheScreen, keepClear } from './rotate.js'
import * as ours from './shelf.js'
import { bindInSilk } from './silk.js'
import { connect as stayOnThePage } from './stay.js'
import * as store from './store.js'
import { connect as offerStrips, takeStrips } from './strips.js'
import { connect as layTheTablet, lendTheTablet } from './tablet.js'
import { connect as showTabs } from './tabs.js'
import { connect as offerTongues } from './tongues.js'
import { connect as goDeeper } from './deeper.js'
import { connect as openDoors } from './doors.js'
import { connect as followPublished } from './published.js'
import { connect as tellAbout } from './about.js'
import { connect as listNames } from './namelist.js'
import { connect as translate } from './translate.js'
import { connect as seeThrough } from './xray.js'
import { fillTheScreen, stayAwake } from './whole.js'
import { keepOurTray, standInTheTray } from './tools.js'

const WALL = 'folio.theme'
const PULL_MS = 1500
const START_MS = 25_000
const NOT_HERE = ['pickFiles', 'pickFolder', 'addFiles', 'addFolder', 'backUp', 'bringBack']
const PAINT = { light: '#eceef1' }

function borrowType() {
  const rules = []
  for (const sheet of window.parent.document.styleSheets) {
    try {
      for (const rule of sheet.cssRules) if (rule.type === CSSRule.FONT_FACE_RULE) rules.push(rule.cssText)
    } catch { }
  }
  const style = document.createElement('style')
  style.textContent = rules.join('\n')
  document.head.append(style)
}

const ownWall = () => localStorage.getItem(WALL) !== null

function follow(app, theme) {
  if (ownWall()) return
  app.theme = theme
  app.setTheme(app.currentMeta()?.look)
  app.setTable()
}

function markOnce(reader) {
  const mark = reader.markFinds.bind(reader)
  let isDue = false
  reader.markFinds = () => {
    if (isDue) return
    isDue = true
    queueMicrotask(() => {
      isDue = false
      mark()
    })
  }
}

function wear({ dress }, app, light) {
  const undress = dress(app, light)
  window.addEventListener('pagehide', ({ persisted }) => { if (!persisted) undress() })
}

async function start() {
  keepToOurs()
  markInOurs()
  steadyThePen()
  takeStrips()
  fillTheScreen()
  borrowType()
  keepClear()
  keepKeys()
  const lent = host.glass?.(window)
  for (const wall of WALLS) if (PAINT[wall.key]) wall.bg = PAINT[wall.key]
  await Promise.all([prepared, store.ready])
  const pulled = place.pull().then((changed) => { books.heard(); return changed }, () => false)
  void ours.begin(pulled)
  let late = true
  let arrange = null
  const app = await new Promise((done, failed) => {
    Object.defineProperty(window, 'folio', {
      configurable: true,
      get: () => undefined,
      set: (made) => {
        Object.defineProperty(window, 'folio', { value: made })
        if (!ownWall()) made.theme = host.theme
        const draw = made.initRenderer.bind(made)
        made.initRenderer = () => { try { draw() } catch (failure) { failed(Object.assign(failure, { unable: true })); throw failure } }
        arrange = made.loadLibrary.bind(made)
        made.loadLibrary = async (...how) => {
          await Promise.race([pulled.then(() => { late = false }), wait(PULL_MS)])
          try {
            await books.relabel()
            await arrange(...how)
            done(made)
          } catch (failure) { failed(failure) }
        }
      },
    })
    import('../js/main.js').catch(failed)
    setTimeout(() => failed(new Error('The reader did not start.')), START_MS)
  })
  app.loadLibrary = (...how) => books.reload(arrange, how)
  for (const name of NOT_HERE) app[name] = () => {}
  app.plainCovers = async () => {}
  app.ui.openCatalogue = () => {}
  app.lexicon.knows = () => false
  app.reader.tapLit = () => false
  app.reader.noteSpot = () => null
  nameIt(document.getElementById('rb-close'), 'Back')
  frameThePrint(app)
  putOnJackets(app)
  lendTheTablet()
  standInTheTray(app)
  keepOurTray(app)
  holdTheNib(app)
  offerStrips(app)
  books.connect(app)
  offerForms(app)
  offerBookmarks(app)
  bindInSilk(app)
  keepStacksLevel(app)
  showTabs(app)
  stayOnThePage(app)
  offerQuotes(app)
  layTheTablet(app)
  goDeeper(app)
  translate(app)
  offerTongues(app)
  seeThrough(app)
  listNames(app)
  openDoors(app)
  followPublished(app)
  lookBeyond(app)
  lookInYourBooks(app)
  ours.connect(app)
  markOnce(app.reader)
  lookAtEdges(app)
  showTheFringe(app)
  followLinks(app)
  tellAbout(app)
  followTheScreen(app)
  keepPace(app)
  const awake = stayAwake(app)
  let desk = null
  const light = followLight(app, { DAY, roomLight, isResting: () => !isShown(), isDesk: () => !!desk?.isOpen() }, host)
  if (lent) wear(lent, app, light)
  desk = lightTheDesk(app, host)

  const { ui } = app
  const count = ui.setCount.bind(ui)
  ui.setCount = (n) => { count(n); host.count?.(n) }
  host.count?.(app.metas.length)

  document.addEventListener('visibilitychange', () => void (document.hidden ? place.flush() : books.catchUp()))
  window.addEventListener('pagehide', place.lastWords)
  if (late) void pulled.then((changed) => { if (changed && app.reader.isOpen) app.libraryDirty = true; else if (changed) void app.loadLibrary() })
  return {
    read: books.read,
    shelf: books.shelf,
    putAway: () => { awake.rest(); return books.putAway() },
    news: books.news,
    show: (on) => {
      show(on)
      if (!on) void Promise.resolve().then(light.rest).catch((failure) => console.warn('light', failure.message))
    },
    desk: { open: desk.open, close: () => { desk.close(); light.comeBack() }, turn: desk.turn },
    lights: desk.lights,
    lamp: light.choose,
    wall: light.paint,
    remove: ours.remove,
    shelve: ours.shelve,
    arrange: ours.arrange,
    theme: (name) => follow(app, name),
    flush: async () => { app.saveNow(); return place.flush() },
    leave: async () => { app.saveNow(); return place.leave() },
  }
}

start().then((reader) => host.connect(reader), (failure) => { console.error(failure); host.failed(failure) })
