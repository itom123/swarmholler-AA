async (address, widths, longest, quality) => {
  const picture = new Image()
  const arrived = new Promise((resolve) => {
    picture.onload = () => resolve(true)
    picture.onerror = () => resolve(false)
  })
  picture.src = address
  if (!(await arrived) || !picture.naturalWidth || !picture.naturalHeight) return null
  const sheet = (wide, high) => {
    const canvas = document.createElement('canvas')
    Object.assign(canvas, { width: wide, height: high })
    const brush = canvas.getContext('2d', { willReadFrequently: true })
    brush.imageSmoothingQuality = 'high'
    return { canvas, brush }
  }

  const [fullWidth, fullHeight] = [picture.naturalWidth, picture.naturalHeight]
  const isFar = (data, one, other) => [0, 1, 2].some((part) => Math.abs(data[one + part] - data[other + part]) > 40)

  const hairline = (isUpright, isFromEnd) => {
    const [along, across] = isUpright ? [fullHeight, fullWidth] : [fullWidth, fullHeight]
    const deep = Math.max(3, Math.round(Math.min(fullWidth, fullHeight) * 0.008)) + 1
    if (across < deep * 4) return 0
    const from = isFromEnd ? across - deep : 0
    const area = isUpright ? [from, 0, deep, along] : [0, from, along, deep]
    const [, , wide, high] = area
    const { brush } = sheet(wide, high)
    brush.drawImage(picture, ...area, 0, 0, wide, high)
    const { data } = brush.getImageData(0, 0, wide, high)
    const at = (line, place) => {
      const depth = isFromEnd ? deep - 1 - line : line
      return 4 * (isUpright ? place * wide + depth : depth * wide + place)
    }
    const places = Array.from({ length: Math.min(along, 400) }, (_, number) => Math.floor(((number + 0.5) * along) / Math.min(along, 400)))
    const unlike = (line, other) => places.filter((place) => isFar(data, at(line, place), other(place))).length / places.length
    const middle = at(0, places[places.length >> 1])
    if (unlike(0, () => middle) > 0.1 || unlike(0, (place) => at(deep - 1, place)) < 0.9) return 0
    for (let line = 1; line < deep; line += 1) if (unlike(line, (place) => at(deep - 1, place)) < 0.1) return line
    return 0
  }

  const [left, right, top, bottom] = [hairline(true, false), hairline(true, true), hairline(false, false), hairline(false, true)]
  const [innerWidth, innerHeight] = [fullWidth - left - right, fullHeight - top - bottom]
  const share = Math.min(1, longest / Math.max(innerWidth, innerHeight))
  const [width, height] = [innerWidth, innerHeight].map((side) => Math.max(1, Math.round(side * share)))

  const drawnAt = (wide) => {
    const high = Math.max(1, Math.round((wide * height) / width))
    let from = picture
    let [x, y, now, tall] = [left, top, innerWidth, innerHeight]
    for (;;) {
      const last = now <= wide * 2
      const next = last ? [wide, high] : [Math.ceil(now / 2), Math.ceil(tall / 2)]
      const { canvas, brush } = sheet(...next)
      brush.fillStyle = '#fff'
      brush.fillRect(0, 0, ...next)
      brush.drawImage(from, x, y, now, tall, 0, 0, ...next)
      if (last) return canvas
      ;[from, x, y, now, tall] = [canvas, 0, 0, ...next]
    }
  }

  const tint = () => {
    const { data } = drawnAt(24).getContext('2d').getImageData(0, 0, 24, Math.max(1, Math.round((24 * height) / width)))
    const heaps = new Map()
    for (let at = 0; at < data.length; at += 4) {
      const [red, green, blue] = data.subarray(at, at + 3)
      const key = ((red >> 5) << 6) | ((green >> 5) << 3) | (blue >> 5)
      const heap = heaps.get(key) ?? [0, 0, 0, 0]
      heaps.set(key, [heap[0] + red, heap[1] + green, heap[2] + blue, heap[3] + 1])
    }
    const [red, green, blue, count] = [...heaps.values()].sort((one, other) => other[3] - one[3])[0]
    return [red, green, blue].map((sum) => Math.round(sum / count).toString(16).padStart(2, '0')).join('')
  }

  const wanted = [...new Set(widths.map((wide) => Math.min(wide, width)))]
  return {
    width,
    height,
    tint: tint(),
    pictures: wanted.map((wide, number) => [widths[number], drawnAt(wide).toDataURL('image/webp', quality).split(',')[1]]),
  }
}
