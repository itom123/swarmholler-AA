declare module 'virtual:lent-glass' {
  export default function lend(page: Window): typeof import('./index')
}
