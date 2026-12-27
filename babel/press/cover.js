async (address, longest) => {
  const picture = new Image()
  const arrived = new Promise((resolve) => {
    picture.onload = () => resolve(true)
    picture.onerror = () => resolve(false)
  })
  picture.src = address
  if (!(await arrived)) return null
  const { naturalWidth, naturalHeight } = picture
  if (!naturalWidth || !naturalHeight) return null
  const share = Math.min(1, longest / Math.max(naturalWidth, naturalHeight))
  const canvas = document.createElement('canvas')
  canvas.width = Math.max(1, Math.round(naturalWidth * share))
  canvas.height = Math.max(1, Math.round(naturalHeight * share))
  const brush = canvas.getContext('2d')
  brush.fillStyle = '#fff'
  brush.fillRect(0, 0, canvas.width, canvas.height)
  brush.imageSmoothingQuality = 'high'
  brush.drawImage(picture, 0, 0, canvas.width, canvas.height)
  return {
    natural: [naturalWidth, naturalHeight],
    made: [canvas.width, canvas.height],
    data: canvas.toDataURL('image/jpeg', 0.86).split(',')[1],
  }
}
