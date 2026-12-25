import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './fonts.css'
import './app.css'
import './ui/parts.css'
import './rail.css'
import './results.css'
import './host.css'
import { App } from './App'
import { GlassStart } from './ui/GlassStart'
import { glassStarted } from './ui/glass-start'

const GLASS_WAIT_MS = 300

const forced = new URLSearchParams(location.search).get('theme')
const media = matchMedia('(prefers-color-scheme: dark)')
const applyTheme = () =>
  document.documentElement.setAttribute('data-theme', forced === 'dark' || forced === 'light' ? forced : media.matches ? 'dark' : 'light')
applyTheme()
media.addEventListener('change', applyTheme)

void Promise.race([glassStarted, new Promise((late) => setTimeout(late, GLASS_WAIT_MS))]).then(() => {
  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <GlassStart><App /></GlassStart>
    </StrictMode>,
  )
})
