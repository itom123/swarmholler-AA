/**
 * The app frame: global header (by role), route switch with access rules, footer, the one toaster,
 * and (prototype builds only) the Prototype controls.
 *
 * Access rules (R1, 03 §1):
 *   /me…            members and admins; visitors go to /login?next=…
 *   /admin…         admins; visitors go to /login?next=…, members see "Admin only" (403)
 *   /item/<id>      public items for anyone; private items only for owner/admin, everyone else gets the 404 page
 *   /               members and admins: the existing search page, untouched; visitors: the public library home
 */
import { useEffect, type ComponentType } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { GlassDropdownMenu, GlassDropdownMenuContent, GlassDropdownMenuItem, GlassDropdownMenuSeparator, GlassDropdownMenuTrigger } from '@/components/liquid-glass/glass-dropdown-menu'
import { GlassToaster } from '@/components/liquid-glass/glass-toast'
import { App } from '@/App'
import { T } from '@/library/copy'
import type { PreviewPlan } from '@/library/preview'
import type { Adapter } from '@/library/types'
import { actions, useStore, viewerOf } from '@/proto/store'
import { Avatar } from '@/ui/kit'
import { AdminOnly, ForgotPassword, Login, NotFound, Register, ResetPassword, VisitorHome, Waitlist, WaitlistStatus } from '@/views/access'
import { AdminArea } from '@/views/admin'
import { ItemEditPage, ItemPage, ProfileHome, PublicShelf, UploadPage } from '@/views/member'
import { S } from './copy'
import { A, navigate, useRoute, type Route } from './router'
import { toast } from './toast'

type DockProps = { plan: PreviewPlan; onClearJobs: () => void }

export function Shell({ adapter, preview, Dock }: { adapter: Adapter; preview: PreviewPlan | null; Dock?: ComponentType<DockProps> }) {
  const route = useRoute()
  const viewer = useStore(viewerOf)
  const loaded = useStore((s) => (s as unknown as { loaded?: boolean }).loaded === true)
  const role = viewer?.role ?? 'visitor'
  const isLibrary = route.path === '/' && role !== 'visitor'

  // Operator decision #1: visitors get no library feature until approved and signed in.
  // Only the public entry pages are reachable without a session.
  const publicRoutes = new Set(['', 'waitlist', 'login', 'forgot-password', 'reset-password', 'register'])
  const needsSignIn = loaded && role === 'visitor' && !publicRoutes.has(route.parts[0] ?? '')
  useEffect(() => {
    if (needsSignIn) {
      const next = route.path + (route.query.toString() ? `?${route.query}` : '')
      navigate(`/login?next=${encodeURIComponent(next)}`, { replace: true })
    }
  }, [needsSignIn, route])

  return (
    <>
      <a className="skip" href="#main">
        {S.skip}
      </a>
      <div className="page-band">
        <Header route={route} />
      </div>
      {!loaded ? null : isLibrary ? (
        // The existing search / downloads / results page, visually intact (R4.8).
        <App adapter={adapter} preview={preview} Dock={Dock} />
      ) : (
        <main className="page route-page" id="main" tabIndex={-1}>
          <div className="col">{needsSignIn ? null : <View route={route} role={role} />}</div>
          <footer className="foot col">
            <p>{T.footLeft}</p>
            <p>{T.footRight}</p>
          </footer>
        </main>
      )}
      <GlassToaster toaster={toast} side="bottom" align="end" />
      {loaded && !isLibrary && preview && Dock && <Dock plan={preview} onClearJobs={() => {}} />}
    </>
  )
}

function View({ route, role }: { route: Route; role: 'visitor' | 'member' | 'admin' }) {
  const [a, b, c] = route.parts
  switch (a) {
    case undefined:
      return <VisitorHome />
    case 'waitlist':
      return b ? <WaitlistStatus token={b} /> : <Waitlist />
    case 'login':
      return <Login />
    case 'forgot-password':
      return <ForgotPassword />
    case 'reset-password':
      return <ResetPassword />
    case 'register':
      return <Register />
    case 'item':
      return b ? <ItemPage id={b} /> : <NotFound />
    case 'u':
      return b ? <PublicShelf handle={b} /> : <NotFound />
    case 'me':
      if (!b) return <ProfileHome />
      if (b === 'upload') return <UploadPage />
      if (b === 'items' && c) return <ItemEditPage id={c} />
      return <NotFound />
    case 'admin':
      return role === 'admin' ? <AdminArea section={b ?? 'overview'} /> : <AdminOnly />
    case 'downloads':
      navigate('/', { replace: true })
      return null
    default:
      return <NotFound />
  }
}

/* --------------------------------------------------------------------------------- header */

function Header({ route }: { route: Route }) {
  const viewer = useStore(viewerOf)
  const role = viewer?.role ?? 'visitor'
  const here = (p: string) => (route.path === p || (p !== '/' && route.path.startsWith(p + '/')) ? 'page' : undefined)

  const signOut = () => {
    actions.signOut()
    navigate('/', { replace: true })
    toast(S.signedOut)
  }

  return (
    <header className="gh col" role="banner">
      <div className="gh__row">
        {/* The visible text is the link's name (WCAG 2.5.3); on phones the words are visually hidden, not removed. */}
        <A to="/" className="gh__brand" title={S.brandA11y}>
          <span className="idx">261216</span>{' '}
          <span className="gh__brand-text">{T.eyebrow}</span>
        </A>

        {role !== 'visitor' && (
          <nav className="gh__nav" aria-label={S.navA11y}>
            <A to="/" className="gh__link" aria-current={route.path === '/' ? 'page' : undefined}>
              {S.nav.search}
            </A>
            <A to="/me" className="gh__link" aria-current={here('/me')}>
              {S.nav.home}
            </A>
            {role === 'admin' && (
              <A to="/admin" className="gh__link" aria-current={here('/admin')}>
                {S.nav.admin}
              </A>
            )}
          </nav>
        )}

        <div className="gh__end">
          {role === 'visitor' ? (
            <>
              {route.path !== '/login' && (
                <A to="/login" className="gh__text-link">
                  {S.nav.signIn}
                </A>
              )}
              {route.path !== '/waitlist' && (
                <GlassButton size="md" onClick={() => navigate('/waitlist')}>
                  {/* Narrow phones show the short label; the full one stays the accessible name. */}
                  <span className="gh__label-long">{S.nav.requestInvite}</span>
                  <span className="gh__label-short" aria-hidden>
                    {S.nav.requestInviteShort}
                  </span>
                </GlassButton>
              )}
            </>
          ) : (
            <GlassDropdownMenu>
              {/* Sizing lives in .gh__account (shell.css): a true 44 px circle on phones, a name pill from 640 px. */}
              <GlassDropdownMenuTrigger className="gh__account">
                <Avatar name={viewer!.displayName} size={32} />
                <span className="gh__who">{viewer!.displayName}</span>
                <span className="visually-hidden">{S.accountA11ySuffix}</span>
              </GlassDropdownMenuTrigger>
              <GlassDropdownMenuContent align="end" className="gh__menu">
                {/* Who is signed in. Decorative for assistive tech: the trigger's name already says it.
                    data-glass-item: arrives with the items, as the kit's list children do (glass-popup.tsx). */}
                <div className="gh__menu-who" data-glass-item="" aria-hidden>
                  <Avatar name={viewer!.displayName} size={36} />
                  <span className="gh__menu-id">
                    <span className="gh__menu-name">{viewer!.displayName}</span>
                    <span className="gh__menu-handle">
                      @{viewer!.username}
                      {role === 'admin' ? ` · ${S.menu.adminBadge}` : ''}
                    </span>
                  </span>
                </div>
                <GlassDropdownMenuSeparator />
                <GlassDropdownMenuItem onClick={() => navigate('/')}>{S.menu.search}</GlassDropdownMenuItem>
                <GlassDropdownMenuItem onClick={() => navigate('/me')}>{S.menu.home}</GlassDropdownMenuItem>
                <GlassDropdownMenuItem onClick={() => navigate('/me?focus=uploads')}>{S.menu.uploads}</GlassDropdownMenuItem>
                {role === 'admin' && <GlassDropdownMenuItem onClick={() => navigate('/admin')}>{S.menu.admin}</GlassDropdownMenuItem>}
                <GlassDropdownMenuSeparator />
                <GlassDropdownMenuItem onClick={signOut}>{S.menu.signOut}</GlassDropdownMenuItem>
              </GlassDropdownMenuContent>
            </GlassDropdownMenu>
          )}
        </div>
      </div>
    </header>
  )
}
