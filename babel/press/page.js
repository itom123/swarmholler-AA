(task, ...values) => {
  const root = document.documentElement
  const INK = 'img, svg, video, canvas, object, embed, math, table, hr'
  const WIDE = 'table, pre, math, svg, figure'
  const AROUND_LINKS = 'span, sup, sub, small, font, b, i, em, strong, u'
  const LEAST = 0.2
  const PASSES = 3
  const CLEAR = 4
  const MOSTLY = 0.6
  const UNSEEN = 'title, desc, metadata, style, script, noscript, template'
  const FROM_THE_RIGHT = /^(?:ar|he|iw|fa|ur|yi)\b/i

  const RULES = `
    @page { size: auto !important; margin: .72in .64in !important }
    html, body { width: auto !important; max-width: none !important; margin: 0 !important; float: none !important; columns: auto !important }
    html { padding: 0 ${CLEAR}px !important }
    body { padding: 0 !important; overflow-wrap: break-word }
    :where(body) { font-family: Georgia, serif; line-height: 1.4 }
    :where(body:lang(zh), body:lang(ja), body:lang(ko)) { line-height: 1.7 }
    div, section, article, figure, p, blockquote, ul, ol, dl, aside { max-width: 100% !important; box-sizing: border-box }
    img, svg, video { max-width: 100% !important; max-height: 6.9in !important; object-fit: contain; break-inside: avoid }
    pre { white-space: pre-wrap !important }
    :is(p, div):has(> img:only-child) { text-indent: 0 !important }
    a, a * { color: inherit !important; text-decoration: none !important }
    figure, pre, tr { break-inside: avoid }
    p { orphans: 2; widows: 2 }
    h1, h2, h3, h4 { break-after: avoid }`
  const FULL = `
    @page { size: auto !important; margin: 0 !important }
    html, body { width: 100vw !important; height: 100vh !important; margin: 0 !important; padding: 0 !important; overflow: hidden !important; background: none !important }
    :is(img, svg)[data-full] { position: fixed !important; inset: 0 !important; width: 100vw !important; height: 100vh !important; max-width: none !important; max-height: none !important; margin: 0 !important; object-fit: contain !important }`
  const ONCE = 'html, body { overflow: hidden !important }'

  const add = (rules) => {
    const style = document.createElementNS('http://www.w3.org/1999/xhtml', 'style')
    style.textContent = rules
    ;(document.head ?? root).append(style)
  }

  function hasWords() {
    const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT)
    while (walk.nextNode()) {
      const { data, parentElement } = walk.currentNode
      if (data.trim() && !parentElement.closest(UNSEEN) && parentElement.checkVisibility({ visibilityProperty: true })) return true
    }
    return false
  }

  function lonePicture() {
    if (!document.body || hasWords()) return null
    const drawn = [...document.body.querySelectorAll(INK)].filter((part) => !part.parentElement.closest(INK))
    return drawn.length === 1 && drawn[0].matches('img, svg') ? drawn[0] : null
  }

  function nameOf(picture) {
    const shown = picture.matches('svg') ? picture.querySelector('image') : picture
    const address = shown?.currentSrc || shown?.href?.baseVal
    if (!address || !URL.canParse(address, document.baseURI)) return ''
    const path = new URL(address, document.baseURI).pathname.slice(1)
    try {
      return decodeURIComponent(path)
    } catch {
      return path
    }
  }

  function shapeOf(picture) {
    const inner = picture.matches('svg') ? picture.viewBox?.baseVal : null
    const [width, height] = inner?.width ? [inner.width, inner.height] : [picture.naturalWidth || picture.clientWidth, picture.naturalHeight || picture.clientHeight]
    return width > 0 && height > 0 ? [width, height] : null
  }

  function isLinkBlue(part) {
    const [red, green, blue] = (getComputedStyle(part).color.match(/[\d.]+/g) ?? []).map(Number)
    return blue > 90 && blue > 1.4 * Math.max(red, green)
  }

  function calmLinks() {
    for (const link of document.querySelectorAll('a[href]')) {
      const words = link.textContent.trim()
      for (let part = link.parentElement; words && part?.matches(AROUND_LINKS) && part.textContent.trim() === words; part = part.parentElement) {
        if (!isLinkBlue(part)) continue
        part.style.setProperty('color', 'inherit', 'important')
        part.style.setProperty('text-decoration', 'none', 'important')
      }
    }
  }

  function keepPicturesOnTheirPage() {
    for (const picture of document.querySelectorAll('img, svg')) {
      const { float, marginTop, marginBottom } = getComputedStyle(picture)
      const above = parseFloat(marginTop)
      if (float === 'none' || !(above < 0)) continue
      picture.style.setProperty('margin-top', '0', 'important')
      picture.style.setProperty('margin-bottom', `${Math.max(0, parseFloat(marginBottom) + above)}px`, 'important')
    }
  }

  function extent() {
    const boxes = [...(document.body?.querySelectorAll('*') ?? [])].map((part) => part.getBoundingClientRect()).filter(({ width, height }) => width > 0 && height > 0)
    return boxes.length ? [Math.max(...boxes.map(({ right }) => right)), Math.max(...boxes.map(({ bottom }) => bottom))].map(Math.ceil) : [innerWidth, innerHeight]
  }

  function said() {
    const words = document.querySelector('meta[name="viewport" i]')?.getAttribute('content') ?? ''
    const of = (name) => parseFloat(words.match(new RegExp(`${name}\\s*=\\s*([\\d.]+)`))?.[1])
    return of('width') > 0 && of('height') > 0 ? [of('width'), of('height')] : null
  }

  return {
    isBroken: () => !!document.querySelector('parsererror') || !document.body && root.localName !== 'svg',

    rests: () => document.fonts.status === 'loaded' && [...document.images].every(({ complete }) => complete),

    picture() {
      const picture = lonePicture()
      const shape = picture && shapeOf(picture)
      if (!shape) return null
      const { width, height } = picture.getBoundingClientRect()
      return { name: nameOf(picture), shape: shape[0] / shape[1], fills: width >= MOSTLY * innerWidth || height >= MOSTLY * innerHeight }
    },

    sheet: (stated) => said() ?? (root.localName === 'svg' ? shapeOf(root) : null) ?? stated ?? (lonePicture() && shapeOf(lonePicture())) ?? extent(),

    dress(kind, language, marks, shownBefore) {
      if (language && !root.lang && !document.body?.lang && !root.getAttribute('xml:lang')) root.lang = language
      if (kind === 'flowing' && FROM_THE_RIGHT.test(language) && !document.querySelector('[dir]')) root.dir = 'rtl'
      for (const picture of shownBefore ? document.querySelectorAll('img, svg') : []) {
        if (nameOf(picture) === shownBefore) picture.style.setProperty('display', 'none', 'important')
      }
      if (kind === 'full') lonePicture().dataset.full = ''
      add({ full: FULL, fixed: ONCE, flowing: RULES }[kind])
      if (kind === 'flowing') {
        calmLinks()
        keepPicturesOnTheirPage()
      }
      const links = document.createElement('div')
      links.hidden = true
      for (const mark of marks) links.append(Object.assign(document.createElement('a'), { href: `#${encodeURIComponent(mark)}` }))
      if (marks.length) document.body?.append(links)
    },

    fit() {
      const end = root.clientWidth - CLEAR
      const made = new Map()
      for (let pass = 0; pass < PASSES; pass += 1) {
        for (const part of document.querySelectorAll(WIDE)) {
          if (part.parentElement?.closest('table, svg, math')) continue
          const { left, right, width } = part.getBoundingClientRect()
          if (right <= end + 1 || width < 1) continue
          made.set(part, Math.max(LEAST, (made.get(part) ?? 1) * Math.max(0.5, (end - left) / width)))
          part.style.setProperty('zoom', String(made.get(part)), 'important')
        }
      }
      return root.scrollWidth - root.clientWidth
    },
  }[task](...values)
}
