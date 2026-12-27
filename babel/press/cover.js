async (address, widths, longest, quality) => {
  const picture = new Image()
  const arrived = new Promise((resolve) => {
    picture.onload = () => resolve(true)
    picture.onerror = () => resolve(false)
  })
  picture.src = address
  if (!(await arrived) || !picture.naturalWidth || !picture.naturalHeight) return null
  const share = Math.min(1, longest / Math.max(picture.naturalWidth, picture.naturalHeight))
  const [width, height] = [picture.naturalWidth, picture.naturalHeight].map((side) => Math.max(1, Math.round(side * share)))

  const sheet = (wide, high) => {
    const canvas = document.createElement('canvas')
    Object.assign(canvas, { width: wide, height: high })
    const brush = canvas.getContext('2d', { willReadFrequently: true })
    brush.imageSmoothingQuality = 'high'
    return { canvas, brush }
  }

  const drawnAt = (wide) => {
    const high = Math.max(1, Math.round((wide * height) / width))
    let from = picture
    let [now, tall] = [picture.naturalWidth, picture.naturalHeight]
    for (;;) {
      const last = now <= wide * 2
      const next = last ? [wide, high] : [Math.ceil(now / 2), Math.ceil(tall / 2)]
      const { canvas, brush } = sheet(...next)
      brush.fillStyle = '#fff'
      brush.fillRect(0, 0, ...next)
      brush.drawImage(from, 0, 0, ...next)
      if (last) return canvas
      ;[from, now, tall] = [canvas, ...next]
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
