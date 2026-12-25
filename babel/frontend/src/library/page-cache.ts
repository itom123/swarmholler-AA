export function createPageCache<T>(limit = 40) {
  const pages = new Map<string, T>()
  return {
    get(key: string): T | undefined {
      const found = pages.get(key)
      if (found !== undefined) {
        pages.delete(key)
        pages.set(key, found)
      }
      return found
    },
    set(key: string, value: T) {
      pages.delete(key)
      pages.set(key, value)
      if (pages.size > limit) pages.delete(pages.keys().next().value!)
    },
    delete: (key: string) => pages.delete(key),
  }
}
