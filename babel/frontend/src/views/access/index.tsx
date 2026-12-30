import { useEffect, useRef, useState, type ReactNode } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { Checkbox } from '@/components/liquid-glass/controls/Checkbox'
import { A, navigate, safeNext, useRoute } from '@/app/router'
import { toast } from '@/app/toast'
import { AC } from '@/copy/access'
import { actions, useStore, type InviteCheck, type LibraryAccess } from '@/proto/store'
import { ActionButton } from '@/ui/ActionButton'
import { EyeIcon, EyeOffIcon } from '@/ui/icons'
import { Notice, PageHead, Panel, TextArea, TextField, useTitle } from '@/ui/kit'
import { INK } from '@/ui/tones'
import './access.css'

type Problems = Record<string, string | null>
type Turnstile = { render: (at: HTMLElement, options: Record<string, unknown>) => string; remove?: (id: string) => void }

const turnstileOf = () => (window as unknown as { turnstile?: Turnstile }).turnstile
const isEmail = (value: string) => /^\S+@\S+\.\S+$/.test(value.trim())
const isUsername = (value: string) => /^[a-z0-9_]{3,32}$/i.test(value.trim())
const weakOrMismatched = (password: string, confirm: string): Problems =>
  password.length < 12 ? { password: AC.errors.weak } : password !== confirm ? { confirm: AC.errors.mismatch } : {}

function useForm() {
  const [problems, setProblems] = useState<Problems>({})
  const refuse = (found: Problems): never => {
    setProblems(found)
    throw new Error('refused')
  }
  const check = (found: Problems) => {
    if (Object.values(found).some(Boolean)) refuse(found)
    setProblems({})
  }
  return { problems, check, refuse, field: (name: string, set: (value: string) => void) => (value: string) => { set(value); setProblems((before) => ({ ...before, [name]: null })) } }
}

function useTurnstile() {
  const siteKey = useStore((s) => s.turnstileSiteKey ?? null)
  const place = useRef<HTMLDivElement>(null)
  const token = useRef<string | null>(null)
  const [round, setRound] = useState(0)
  useEffect(() => {
    if (!siteKey) return
    let id: string | undefined
    let here = true
    const set = (next: string | null) => { token.current = next }
    const render = () => {
      if (!here || !place.current) return
      id = turnstileOf()?.render(place.current, {
        sitekey: siteKey,
        theme: document.documentElement.getAttribute('data-theme'),
        callback: set,
        'expired-callback': () => set(null),
        'error-callback': () => set(null),
      })
    }
    if (turnstileOf()) render()
    else {
      const script = document.querySelector<HTMLScriptElement>('script[data-babel-turnstile]') ?? document.head.appendChild(Object.assign(document.createElement('script'), { src: 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit', async: true }))
      script.dataset.babelTurnstile = ''
      script.addEventListener('load', render, { once: true })
    }
    return () => {
      here = false
      set(null)
      if (id !== undefined) turnstileOf()?.remove?.(id)
    }
  }, [siteKey, round])
  return { token, again: () => setRound((n) => n + 1), widget: siteKey && <div key={round} ref={place} className="access__check" /> }
}

function Access({ title, byline, children }: { title: string; byline?: ReactNode; children?: ReactNode }) {
  return <div className="access"><PageHead title={title} byline={byline} />{children}</div>
}

function AccessForm({ children }: { children: ReactNode }) {
  return <Panel><form className="access__form" noValidate onSubmit={(event) => event.preventDefault()}>{children}</form></Panel>
}

function Submit({ label, pending, done, onAction }: { label: string; pending: string; done: string; onAction: () => Promise<void> }) {
  return <ActionButton type="submit" size="lg" material="tinted" className={INK} pendingLabel={pending} successLabel={done} errorLabel={AC.tryAgain} onAction={onAction}>{label}</ActionButton>
}

function Go({ to, children }: { to: string; children: string }) {
  return <GlassButton size="lg" material="tinted" className={INK} onClick={() => navigate(to)}>{children}</GlassButton>
}

type PasswordProps = { label?: string; name: string; value: string; onChange: (value: string) => void; fresh?: boolean; error?: string | null }

function PasswordField({ label = AC.password, name, value, onChange, fresh, error }: PasswordProps) {
  const [visible, setVisible] = useState(false)
  const toggle = visible ? AC.hidePassword : AC.showPassword
  return (
    <TextField
      label={label}
      name={name}
      type={visible ? 'text' : 'password'}
      value={value}
      onChange={onChange}
      autoComplete={fresh ? 'new-password' : 'current-password'}
      placeholder={fresh ? AC.passwordRule : undefined}
      error={error}
      end={<button type="button" className="field-clear access__eye" aria-label={toggle} title={toggle} aria-pressed={visible} onClick={() => setVisible(!visible)}>{visible ? <EyeOffIcon /> : <EyeIcon />}</button>}
    />
  )
}

export function VisitorHome() {
  useTitle(undefined)
  return (
    <div className="hero">
      <h1 className="hero__name">{AC.name}</h1>
      <div className="hero__actions">
        <Go to="/login">{AC.signIn}</Go>
        <GlassButton size="lg" onClick={() => navigate('/waitlist')}>{AC.request}</GlassButton>
      </div>
    </div>
  )
}

export function Membership({ access }: { access: Exclude<LibraryAccess, 'granted'> }) {
  const [note, setNote] = useState('')
  const { problems, check, refuse } = useForm()
  const submit = async () => {
    check({})
    try { await actions.apply(note) } catch (failure) {
      refuse({ note: (failure as Error).message || AC.errors.failed })
    }
  }

  return (
    <Access title={AC.membership[access]}>
      {access === 'locked' && (
        <AccessForm>
          <TextArea label={AC.waitlist.note} name="note" value={note} onChange={setNote} optional placeholder={AC.waitlist.noteExample} rows={3} maxLength={400} />
          {problems.note && <Notice tone="crit">{problems.note}</Notice>}
          <div className="access__end"><Submit label={AC.waitlist.send} pending={AC.sending} done={AC.sent} onAction={submit} /></div>
        </AccessForm>
      )}
    </Access>
  )
}

export function Login() {
  const route = useRoute()
  const [identifier, setIdentifier] = useState('')
  const [password, setPassword] = useState('')
  const { problems, check, refuse, field } = useForm()
  const { token, again, widget } = useTurnstile()

  const submit = async () => {
    check({ identifier: identifier.trim() ? null : AC.errors.identifier, password: password ? null : AC.errors.password })
    const result = await actions.signIn(identifier, password, token.current)
    if (!result.ok) {
      again()
      return refuse({ password: result.error && /verification|offline/i.test(result.error) ? result.error : AC.login.invalid })
    }
    navigate(safeNext(route.query.get('next'), '/'), { replace: true })
  }

  return (
    <Access title={AC.signIn}>
      {route.query.get('reason') === 'expired' && <Notice tone="info">{AC.login.ended}</Notice>}
      <AccessForm>
        <TextField label={AC.identifier} name="identifier" value={identifier} onChange={field('identifier', setIdentifier)} autoComplete="username" error={problems.identifier} />
        <PasswordField name="password" value={password} onChange={field('password', setPassword)} error={problems.password} />
        {widget}
        <div className="access__end">
          <A className="quiet-link" to="/forgot-password">{AC.login.forgot}</A>
          <Submit label={AC.signIn} pending={AC.login.signingIn} done={AC.login.signedIn} onAction={submit} />
        </div>
      </AccessForm>
    </Access>
  )
}

export function Waitlist() {
  const [displayName, setDisplayName] = useState('')
  const [email, setEmail] = useState('')
  const [desiredUsername, setDesiredUsername] = useState('')
  const [note, setNote] = useState('')
  const [consent, setConsent] = useState(false)
  const [website, setWebsite] = useState('')
  const [sent, setSent] = useState<'received' | 'verification' | null>(null)
  const { problems, check, refuse, field } = useForm()
  const { token, again, widget } = useTurnstile()

  const submit = async () => {
    check({
      name: displayName.trim().length > 1 ? null : AC.errors.name,
      email: isEmail(email) ? null : AC.errors.email,
      username: isUsername(desiredUsername) ? null : AC.errors.username,
      consent: consent ? null : AC.errors.consent,
    })
    if (website) return setSent('received')
    try {
      const { verificationSent } = await actions.submitWaitlist({ displayName, email, desiredUsername, note, turnstile_token: token.current })
      setSent(verificationSent ? 'verification' : 'received')
    } catch (failure) {
      again()
      refuse({ form: (failure as Error).message || AC.errors.failed })
    }
  }

  if (sent) return <Access title={sent === 'received' ? AC.waitlist.received : AC.waitlist.checkInbox} byline={sent === 'received' ? AC.waitlist.receivedText(email.trim()) : AC.waitlist.checkInboxText} />
  return (
    <Access title={AC.request}>
      <AccessForm>
        <TextField label={AC.displayName} name="display-name" value={displayName} onChange={field('name', setDisplayName)} autoComplete="name" error={problems.name} />
        <TextField label={AC.email} name="email" type="email" value={email} onChange={field('email', setEmail)} autoComplete="email" error={problems.email} />
        <TextField label={AC.username} name="desired-username" value={desiredUsername} onChange={field('username', setDesiredUsername)} autoComplete="username" placeholder={AC.usernameRule} error={problems.username} />
        <TextArea label={AC.waitlist.note} name="note" value={note} onChange={setNote} optional placeholder={AC.waitlist.noteExample} rows={3} maxLength={400} />
        <div>
          <Checkbox checked={consent} onChange={(on) => { setConsent(on); field('consent', () => {})('') }} label={AC.waitlist.consent} color="#0a6cff" />
          {problems.consent && <p className="fld__error" role="alert">{problems.consent}</p>}
        </div>
        {widget}
        <label className="visually-hidden" aria-hidden>{AC.waitlist.website}<input tabIndex={-1} autoComplete="off" value={website} onChange={(event) => setWebsite(event.target.value)} /></label>
        {problems.form && <p className="fld__error" role="alert">{problems.form}</p>}
        <div className="access__end"><Submit label={AC.waitlist.send} pending={AC.sending} done={AC.sent} onAction={submit} /></div>
      </AccessForm>
    </Access>
  )
}

export function WaitlistStatus({ token }: { token: string }) {
  const route = useRoute()
  const verify = token === 'verify'
  const secret = route.query.get('token') ?? token
  const [confirmed, setConfirmed] = useState<boolean | null>(null)
  const asked = useRef(false)
  useEffect(() => {
    if (asked.current) return
    asked.current = true
    void actions.checkRequest(secret, verify).then(setConfirmed)
  }, [verify, secret])
  if (confirmed === null) return null
  return <Access title={confirmed ? AC.status.confirmed : AC.status.waiting} byline={AC.status.text} />
}

export function ForgotPassword() {
  const [identifier, setIdentifier] = useState('')
  const [sent, setSent] = useState(false)
  const { problems, check, refuse, field } = useForm()
  const { token, again, widget } = useTurnstile()

  const submit = async () => {
    check({ identifier: identifier.trim() ? null : AC.errors.identifier })
    try { await actions.requestPasswordReset(identifier, token.current) } catch (failure) {
      again()
      refuse({ identifier: (failure as Error).message })
    }
    setSent(true)
  }

  if (sent) return <Access title={AC.forgot.sentTitle} byline={AC.forgot.sentText} />
  return (
    <Access title={AC.forgot.title}>
      <AccessForm>
        <TextField label={AC.identifier} name="identifier" value={identifier} onChange={field('identifier', setIdentifier)} autoComplete="username" error={problems.identifier} />
        {widget}
        <div className="access__end"><Submit label={AC.forgot.send} pending={AC.sending} done={AC.sent} onAction={submit} /></div>
      </AccessForm>
    </Access>
  )
}

export function ResetPassword() {
  const token = useRoute().query.get('token') ?? ''
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [expired, setExpired] = useState(!token)
  const { problems, check, refuse, field } = useForm()

  const submit = async () => {
    check(weakOrMismatched(password, confirm))
    const result = await actions.resetPassword(token, password)
    if (!result.ok) {
      if (result.error === 'invalid_token') setExpired(true)
      return refuse({ password: AC.errors.weak })
    }
    toast.success(AC.reset.done)
    navigate('/login', { replace: true })
  }

  if (expired) return <Access title={AC.reset.invalid}><div className="access__end"><Go to="/forgot-password">{AC.reset.again}</Go></div></Access>
  return (
    <Access title={AC.reset.title}>
      <AccessForm>
        <PasswordField name="new-password" value={password} onChange={field('password', setPassword)} fresh error={problems.password} />
        <PasswordField label={AC.confirmPassword} name="confirm-password" value={confirm} onChange={field('confirm', setConfirm)} fresh error={problems.confirm} />
        <div className="access__end"><Submit label={AC.reset.save} pending={AC.reset.saving} done={AC.reset.saved} onAction={submit} /></div>
      </AccessForm>
    </Access>
  )
}

export function Register() {
  const token = useRoute().query.get('token') ?? ''
  const [invitation, setInvitation] = useState<InviteCheck | null>(null)
  const [username, setUsername] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const { problems, check, refuse, field } = useForm()

  const asked = useRef(false)
  useEffect(() => {
    if (asked.current) return
    asked.current = true
    void actions.checkInvitation(token).then((answer) => {
      setInvitation(answer)
      if (answer.state === 'valid') { setUsername(answer.desiredUsername); setDisplayName(answer.displayName) }
    })
  }, [token])

  const submit = async () => {
    check({
      username: isUsername(username) ? null : AC.errors.username,
      name: displayName.trim() ? null : AC.errors.name,
      ...weakOrMismatched(password, confirm),
    })
    const result = await actions.register(token, { username, displayName, password })
    if (!result.ok) {
      if (result.error === 'invalid_token') setInvitation({ state: 'invalid' })
      return refuse(result.error === 'username_taken' ? { username: AC.errors.taken } : { password: AC.errors.weak })
    }
    toast.success(AC.register.welcome)
    navigate('/', { replace: true })
  }

  if (!invitation) return null
  if (invitation.state !== 'valid') return <Access title={AC.register.invalid}><div className="access__end"><Go to="/waitlist">{AC.register.again}</Go></div></Access>
  return (
    <Access title={AC.register.title} byline={AC.register.invitedAs(invitation.email)}>
      <AccessForm>
        <TextField label={AC.username} name="username" value={username} onChange={field('username', setUsername)} autoComplete="username" placeholder={AC.usernameRule} error={problems.username} />
        <TextField label={AC.displayName} name="display-name" value={displayName} onChange={field('name', setDisplayName)} autoComplete="name" error={problems.name} />
        <PasswordField name="password" value={password} onChange={field('password', setPassword)} fresh error={problems.password} />
        <PasswordField label={AC.confirmPassword} name="confirm-password" value={confirm} onChange={field('confirm', setConfirm)} fresh error={problems.confirm} />
        <p className="file-note">{AC.register.agree}</p>
        <div className="access__end"><Submit label={AC.register.create} pending={AC.register.creating} done={AC.register.created} onAction={submit} /></div>
      </AccessForm>
    </Access>
  )
}

export function NotFound() {
  return <Access title={AC.notFound.title}><div className="access__end"><Go to="/">{AC.notFound.action}</Go></div></Access>
}

export function AdminOnly() {
  return <Access title={AC.adminOnly.title}><div className="access__end"><Go to="/me">{AC.adminOnly.action}</Go></div></Access>
}
