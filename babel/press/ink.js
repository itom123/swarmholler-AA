async (wide, high) => {
  const AROUND = 500
  const HALF = 2
  const svg = document.querySelector('svg')
  const across = (wide + 2 * AROUND) / HALF
  const down = (high + 2 * AROUND) / HALF
  const canvas = Object.assign(document.createElement('canvas'), { width: across, height: down })
  const brush = canvas.getContext('2d', { willReadFrequently: true })
  const found = []
  const count = svg.querySelectorAll('text').length
  for (let number = 0; number < count; number += 1) {
    const copy = svg.cloneNode(true)
    copy.setAttribute('viewBox', `${-AROUND} ${-AROUND} ${wide + 2 * AROUND} ${high + 2 * AROUND}`)
    copy.setAttribute('width', across)
    copy.setAttribute('height', down)
    copy.querySelector('rect').remove()
    const texts = [...copy.querySelectorAll('text')]
    const { textContent } = texts[number]
    texts.forEach((text, at) => { if (at !== number) text.remove() })
    const address = URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(copy)], { type: 'image/svg+xml' }))
    const picture = new Image()
    picture.src = address
    await picture.decode()
    brush.clearRect(0, 0, across, down)
    brush.drawImage(picture, 0, 0)
    URL.revokeObjectURL(address)
    const { data } = brush.getImageData(0, 0, across, down)
    let ink = 0
    const box = { left: Infinity, right: -Infinity, top: Infinity, bottom: -Infinity }
    for (let y = 0; y < down; y += 1) {
      for (let x = 0; x < across; x += 1) {
        if (data[4 * (y * across + x) + 3] < 60) continue
        const [there, below] = [x * HALF - AROUND, y * HALF - AROUND]
        if (there >= 0 && there < wide && below >= 0 && below < high) ink += 1
        box.left = Math.min(box.left, x)
        box.right = Math.max(box.right, x + 1)
        box.top = Math.min(box.top, y)
        box.bottom = Math.max(box.bottom, y + 1)
      }
    }
    if (box.right < box.left) continue
    const [left, right, top, bottom] = [box.left, box.right, box.top, box.bottom].map((edge) => edge * HALF - AROUND)
    found.push({ text: textContent.trim().slice(0, 60), letters: Math.max(1, (textContent.match(/[\p{L}\p{N}]/gu) ?? []).length), ink, left, right, top, bottom, isCut: left < 0 || top < 0 || right > wide || bottom > high })
  }
  return found
}
