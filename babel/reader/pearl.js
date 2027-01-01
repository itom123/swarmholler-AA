import { host } from './realm.js'

const SCRY = 'https://scry.io'
const LIGHTS = [[4.5, 5, 12, '#7c5cff'], [20.5, 6, 10.5, '#ffb52e'], [19.5, 19, 11.5, '#ff3fa4'], [4.5, 18.5, 11.5, '#12c8ff']]

export const orb = (name) => `<svg class="orb" viewBox="0 0 24 24" fill="none" aria-hidden="true">
  ${LIGHTS.map(([x, y, reach, hue], k) => `<radialGradient id="${name}-${k}" gradientUnits="userSpaceOnUse" cx="${x}" cy="${y}" r="${reach}"><stop stop-color="${hue}"/><stop offset="0.45" stop-color="${hue}" stop-opacity="0.62"/><stop offset="1" stop-color="${hue}" stop-opacity="0"/></radialGradient>`).join('')}
  <radialGradient id="${name}-core" gradientUnits="userSpaceOnUse" cx="12" cy="11.5" r="9.5"><stop stop-color="#fff"/><stop offset="0.5" stop-color="#fff" stop-opacity="0.9"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></radialGradient>
  <linearGradient id="${name}-shine"><stop stop-color="#fff" stop-opacity="0"/><stop offset="0.5" stop-color="#fff" stop-opacity="0.95"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>
  <clipPath id="${name}-ball"><circle cx="12" cy="12" r="12"/></clipPath>
  <circle cx="12" cy="12" r="12" fill="#f3eeff"/>
  ${LIGHTS.map((_, k) => `<circle cx="12" cy="12" r="12" fill="url(#${name}-${k})"/>`).join('')}
  <circle cx="12" cy="12" r="12" fill="url(#${name}-core)"/>
  <g clip-path="url(#${name}-ball)"><rect class="shine" x="-16" y="-6" width="10" height="36" fill="url(#${name}-shine)"/></g>
  <circle cx="12" cy="12" r="11.4" stroke="#fff" stroke-opacity="0.85" stroke-width="1.2"/>
</svg>`

export const RING = '<svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><circle class="way" cx="12" cy="12" r="9"/><circle class="gone" cx="12" cy="12" r="9" pathLength="1"/></svg>'

export function creditLine(app) {
  const at = Object.assign(document.createElement('a'), { className: 'credit', textContent: 'Data via Scry', href: SCRY, rel: 'noopener' })
  at.dataset.ours = ''
  at.addEventListener('click', (event) => {
    event.preventDefault()
    host.outside(SCRY, app.canvas)
  })
  return at
}
