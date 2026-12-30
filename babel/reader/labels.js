const FILE = /\.(?:pdg|jpe?g|jp2|tiff?|png|bmp|gif|djvu|pdf)$/i
const SCANNED = /^0*([1-9]\d*)\.pdg$/i
const LETTERS = /^([a-z])\1*$/i
const MANY_LETTERS = /^([a-z])\1{3,}$/i
const tidied = new WeakMap()

function tidy(nums) {
  const { labels } = nums
  let clean = labels
  if (labels.some((label) => FILE.test(label))) clean = labels.map((label) => SCANNED.exec(label)?.[1] ?? '')
  else if (labels.some((label) => MANY_LETTERS.test(label))) clean = labels.map((label) => (LETTERS.test(label) ? '' : label))
  if (clean === labels) return nums
  return clean.some(Boolean) ? { ...nums, labels: clean } : { ...nums, labels: undefined }
}

export function namesIn(nums) {
  if (!nums?.labels) return nums
  if (!tidied.has(nums.labels)) tidied.set(nums.labels, tidy(nums))
  return tidied.get(nums.labels)
}
