async (addresses, wide, high) => {
  const seen = []
  for (const address of addresses) {
    const picture = new Image()
    const arrived = new Promise((resolve) => {
      picture.onload = () => resolve(true)
      picture.onerror = () => resolve(false)
    })
    picture.src = address
    if (!(await arrived) || !picture.naturalWidth || !picture.naturalHeight) {
      seen.push(null)
      continue
    }
    let [from, now, tall] = [picture, picture.naturalWidth, picture.naturalHeight]
    for (;;) {
      const next = [Math.max(wide, Math.ceil(now / 2)), Math.max(high, Math.ceil(tall / 2))]
      const canvas = document.createElement('canvas')
      Object.assign(canvas, { width: next[0], height: next[1] })
      const brush = canvas.getContext('2d', { willReadFrequently: true })
      brush.imageSmoothingQuality = 'high'
      brush.fillStyle = '#fff'
      brush.fillRect(0, 0, ...next)
      brush.drawImage(from, 0, 0, now, tall, 0, 0, ...next)
      ;[from, now, tall] = [canvas, ...next]
      if (now === wide && tall === high) {
        const { data } = brush.getImageData(0, 0, wide, high)
        seen.push({ width: picture.naturalWidth, height: picture.naturalHeight, small: Array.from(data).filter((_, at) => at % 4 < 3) })
        break
      }
    }
  }
  return seen
}
