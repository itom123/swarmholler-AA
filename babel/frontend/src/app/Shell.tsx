import { Activity, Fragment, useEffect, useRef, useState, type ReactNode } from 'react'
import { GlassButton, GlassLayer } from '@/components/liquid-glass'
import { GlassDropdownMenu, GlassDropdownMenuContent, GlassDropdownMenuItem, GlassDropdownMenuTrigger } from '@/components/liquid-glass/glass-dropdown-menu'
import { GlassToaster } from '@/components/liquid-glass/glass-toast'
import { App } from '@/App'
import { T } from '@/library/copy'
import { forgetNotebooks } from '@/library/notebooks'
import { endReading, leaveBook, readerBelongsTo, themeNow, useReader, useReaderVersion } from '@/library/reader'
import { hangLamp } from '@/library/room'
import type { Adapter } from '@/library/types'
import { bookAt, isArrival } from '@/library/user-library'
import { actions, restrictedAccess, useStore, viewerOf, type Viewer } from '@/proto/store'
import { BookIcon, NotebookIcon, PersonIcon, SearchIcon, ShieldIcon } from '@/ui/icons'
import { Avatar } from '@/ui/kit'
import { LensTabs, type LensTab } from '@/ui/LensTabs'
import { Reader } from '@/ui/Reader'
import { AdminOnly, ForgotPassword, Membership, Login, NotFound, Register, ResetPassword, VisitorHome, Waitlist, WaitlistStatus } from '@/views/access'
import { AdminArea } from '@/views/admin'
import { ItemEditPage, ItemPage, ProfileHome, PublicShelf, UploadPage } from '@/views/member'
import { NotebookPage } from '@/views/notebook'
import { NotesPage } from '@/views/notes'
import { ReadingPage } from '@/views/reading'
import { S } from './copy'
import { focusSearch, moveByRow, wantsSearch } from './keys'
import { A, navigate, useRoute, type Route } from './router'
import { toast } from './toast'

type Place = 'search' | 'reading' | 'notes' | 'profile' | 'admin'
type Addresses = Record<Place, string>

const HOME: Addresses = { search: '/', reading: '/read', notes: '/notes', profile: '/me', admin: '/admin' }
const PUBLIC = new Set(['', 'waitlist', 'login', 'forgot-password', 'reset-password', 'register'])

function placeOf({ path, parts: [first, second] }: Route): Place | null {
  if (path === '/') return 'search'
  if (first === 'notes') return 'notes'
  if (first === 'admin') return 'admin'
  if (first === 'read') return 'reading'
  return first === 'me' && second !== 'items' ? 'profile' : null
}

function Kept({ show, children }: { show: boolean; children: ReactNode }) {
  const opened = useRef(false)
  if (show) opened.current = true
  return opened.current ? <Activity mode={show ? 'visible' : 'hidden'}>{children}</Activity> : null
}

function Redirect({ to }: { to: string }) {
  useEffect(() => navigate(to, { replace: true }), [to])
  return null
}

function Unread({ id = '' }: { id?: string }) {
  const book = useStore((s) => bookAt(id, s))
  return <Redirect to={!id ? '/' : book && isArrival(book) ? '/me?focus=vault' : `/item/${book?.id ?? id}`} />
}

function Page({ children }: { children: ReactNode }) {
  return <main className="page route-page"><div className="col">{children}</div></main>
}

const GOODBYE = 'signed-out'
const useHasNotes = () => useStore((s) => !!s.beta?.includes('paper'))

export function Shell({ adapter }: { adapter: Adapter }) {
  const route = useRoute()
  const viewer = useStore(viewerOf)
  const access = useStore(restrictedAccess)
  const loaded = useStore((s) => s.loaded)
  const role = viewer?.role ?? 'visitor'
  const place = placeOf(route)
  const search = place === 'search' && role !== 'visitor'
  const profile = route.path === '/me' && role !== 'visitor'
  const admin = place === 'admin' && role === 'admin'
  const hasNotes = useHasNotes() && role !== 'visitor'
  const notebook = place === 'notes' && hasNotes ? route.parts[1] ?? null : null
  const notes = place === 'notes' && hasNotes && notebook === null
  const [goodbyes, setGoodbyes] = useState(0)
  const canRead = useReaderVersion() !== null
  const bookId = place === 'reading' ? route.parts[1] ?? null : null
  const book = useStore((s) => (bookId ? bookAt(bookId, s) : null))
  const reading = place === 'reading' && role !== 'visitor' && canRead && (!bookId || !!book)
  const shelf = reading && bookId === null
  const { room, settled } = useReader()
  const lit = reading && room ? { 'data-room': '', 'data-theme': room.tone } : {}
  const onItsWay = useRef<string | null>(null)
  if (role === 'visitor') onItsWay.current = null
  else if (book && isArrival(book)) onItsWay.current = bookId
  const takenAway = !!bookId && !book && onItsWay.current === bookId
  const address = route.path + (route.query.size ? `?${route.query}` : '')
  const section = useRef('overview')
  if (admin) section.current = route.parts[1] ?? 'overview'
  const last = useRef<Addresses>(HOME)
  if (place && (search || admin)) last.current = { ...last.current, [place]: address }
  const from = useRef<Place>(route.parts[0] === 'me' ? 'profile' : 'search')
  if (place) from.current = place

  useEffect(() => {
    readerBelongsTo(viewer?.id ?? null)
    return forgetNotebooks
  }, [viewer?.id])
  useEffect(() => (viewer ? () => { for (const { id } of toast.toasts()) if (id !== GOODBYE) toast.dismiss(id) } : undefined), [viewer?.id])

  useEffect(() => { if (takenAway) leaveBook('/me?focus=vault') }, [takenAway])

  const needsSignIn = loaded && !access && role === 'visitor' && !PUBLIC.has(route.parts[0] ?? '')
  useEffect(() => {
    if (needsSignIn) navigate(`/login?next=${encodeURIComponent(address)}`, { replace: true })
  }, [needsSignIn, address])

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (role === 'visitor' || !wantsSearch(event)) return
      event.preventDefault()
      if (focusSearch()) return
      navigate(last.current.search)
      requestAnimationFrame(focusSearch)
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [role])

  const content = useRef<HTMLDivElement>(null)
  const shownPath = useRef(route.path)
  useEffect(() => {
    if (shownPath.current === route.path) return
    shownPath.current = route.path
    if (document.activeElement === document.body) content.current?.focus({ preventScroll: true })
  }, [route.path])

  return (
    <>
      <a className="skip" href="#main">{T.skip}</a>
      <div className="page-band" data-away={(reading && !shelf) || notebook !== null || undefined} {...lit}>
        <div className="lamp" ref={hangLamp} aria-hidden />
        <Header route={route} place={from.current} addresses={last.current} tone={(reading && settled) || themeNow()} onLeave={() => setGoodbyes((n) => n + 1)} />
      </div>
      <div id="main" className="content" ref={content} tabIndex={-1} onKeyDown={moveByRow}>
        {access ? <Page><Membership access={access} /></Page> : loaded && (
          <Fragment key={viewer?.id ?? 'visitor'}>
            <Kept show={search}><App adapter={adapter} /></Kept>
            <Kept show={shelf}><Page><ReadingPage /></Page></Kept>
            {hasNotes && <Kept key={`notes-${goodbyes}`} show={notes}><Page><NotesPage shown={notes} /></Page></Kept>}
            {notebook !== null && <NotebookPage key={notebook} id={notebook} revision={route.parts[2] ?? null} />}
            <Kept show={profile}><Page><ProfileHome /></Page></Kept>
            <Kept show={admin}><Page><AdminArea section={section.current} /></Page></Kept>
            {viewer && <Reader shown={reading && !shelf} id={bookId} />}
            {!search && !notes && notebook === null && !profile && !admin && !reading && !takenAway && !needsSignIn && <Page><View route={route} role={role} /></Page>}
          </Fragment>
        )}
      </div>
      <GlassToaster toaster={toast} side="bottom" align="end" gather={!reading && !matchMedia('(pointer: coarse)').matches} />
    </>
  )
}

function View({ route, role }: { route: Route; role: Viewer }) {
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
    case 'read':
      return <Unread id={b} />
    case 'u':
      return b ? <PublicShelf handle={b} /> : <NotFound />
    case 'me':
      if (b === 'upload') return <UploadPage />
      if (b === 'items' && c) return <ItemEditPage id={c} />
      return <NotFound />
    case 'admin':
      return role === 'admin' ? null : <AdminOnly />
    case 'downloads':
      return <Redirect to="/" />
    default:
      return <NotFound />
  }
}

const PLACES: readonly Omit<LensTab<Place>, 'to'>[] = [
  { value: 'search', label: S.nav.search, icon: <SearchIcon /> },
  { value: 'reading', label: S.nav.reading, icon: <BookIcon /> },
  { value: 'notes', label: S.nav.notes, icon: <NotebookIcon /> },
  { value: 'profile', label: S.nav.profile, icon: <PersonIcon /> },
  { value: 'admin', label: S.nav.admin, icon: <ShieldIcon /> },
]

function Header({ route, place, addresses, tone, onLeave }: { route: Route; place: Place; addresses: Addresses; tone: string; onLeave: () => void }) {
  const viewer = useStore(viewerOf)
  const access = useStore(restrictedAccess)
  const here = placeOf(route)
  const shown: Partial<Record<Place, boolean>> = { admin: viewer?.role === 'admin', reading: useReaderVersion() !== null, notes: useHasNotes() }
  const tabs = PLACES
    .filter(({ value }) => shown[value] !== false)
    .map((tab) => ({ ...tab, to: tab.value === here ? HOME[tab.value] : addresses[tab.value] }))

  const signOut = async () => {
    onLeave()
    await endReading()
    try { await actions.signOut() } catch {
      toast.error(S.signOutFailed)
      return
    }
    navigate('/', { replace: true })
    toast(S.signedOut, { id: GOODBYE })
  }

  return (
    <header className="gh col" role="banner">
      <A to="/" className="gh__brand" title={S.brandA11y}>
        <span className="idx">261216</span>{' '}
        <span className="gh__brand-text">{T.eyebrow}</span>
      </A>

      {viewer && (
        <nav className="gh__nav" aria-label={S.navA11y} data-tabs={tabs.length} data-glass-host="">
          <GlassLayer swell={false} />
          <LensTabs label={S.navA11y} value={place} tabs={tabs} className="lens-tabs--places" tone={tone} />
        </nav>
      )}

      <div className="gh__end">
        {viewer ? (
          <GlassDropdownMenu>
            <GlassDropdownMenuTrigger className="gh__account">
              <Avatar name={viewer.displayName} size={32} />
              <span className="gh__who">{viewer.displayName}</span>
              <span className="visually-hidden">{S.accountA11ySuffix}</span>
            </GlassDropdownMenuTrigger>
            <GlassDropdownMenuContent align="end">
              <GlassDropdownMenuItem onSelect={() => navigate('/me?focus=account')}>{S.menu.account}</GlassDropdownMenuItem>
              <GlassDropdownMenuItem onSelect={() => void signOut()}>{S.menu.signOut}</GlassDropdownMenuItem>
            </GlassDropdownMenuContent>
          </GlassDropdownMenu>
        ) : access ? (
          <GlassButton size="md" onClick={signOut}>{S.menu.signOut}</GlassButton>
        ) : route.path !== '/' && (
          <>
            {route.path !== '/login' && <GlassButton size="md" onClick={() => navigate('/login')}>{S.nav.signIn}</GlassButton>}
            {route.path !== '/waitlist' && (
              <GlassButton size="md" onClick={() => navigate('/waitlist')}>
                <span className="gh__label-long">{S.nav.requestInvite}</span>
                <span className="gh__label-short" aria-hidden>{S.nav.requestInviteShort}</span>
              </GlassButton>
            )}
          </>
        )}
      </div>
    </header>
  )
}
