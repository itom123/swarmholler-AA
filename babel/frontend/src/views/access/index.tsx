import { useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { GlassActionButton, GlassButton } from '@/components/liquid-glass'
import { Checkbox } from '@/components/liquid-glass/controls/Checkbox'
import { AsciiGlitch } from '@/ui/AsciiGlitch'
import { A, navigate, safeNext, useRoute } from '@/app/router'
import { toast } from '@/app/toast'
import { actions, getState, searchPublic, useStore, type Item } from '@/proto/store'
import { AC } from '@/copy/access'
import { fill } from '@/library/copy'
import { Monogram, Notice, Narrow, PageHead, Panel, TextArea, TextField } from '@/ui/kit'
import './access.css'

const wait = (ms: number) => new Promise<void>((resolve) => window.setTimeout(resolve, ms))

function PasswordMeter({ value }: { value: string }) {
  const score = value.length >= 12 ? (/[A-Z]/.test(value) ? 3 : 2) : value.length >= 8 ? 1 : 0
  const label = score >= 2 ? AC.reset.strengthGood : score === 1 ? AC.reset.strengthNearly : AC.reset.strengthShort
  return (
    <div className="ac-strength" aria-live="polite">
      <div className="ac-strength__head">
        <span>{AC.reset.strengthLabel}</span>
        <span>{label}</span>
      </div>
      <div className="ac-strength__bars" aria-hidden>
        {[0, 1, 2, 3].map((n) => <span key={n} className="ac-strength__bar" data-on={n < score ? 'true' : undefined} />)}
      </div>
      <p className="fld__hint">{AC.reset.strengthHint}</p>
    </div>
  )
}

function PasswordEnd({ visible, onToggle, show, hide }: { visible: boolean; onToggle: () => void; show: string; hide: string }) {
  return (
    <GlassButton type="button" size="sm" material="clear" className="ac-password-toggle" onClick={onToggle} aria-label={visible ? hide : show}>
      {visible ? hide : show}
    </GlassButton>
  )
}

/**
 * Cloudflare Turnstile, rendered only when the server reports both saved keys. The site key is
 * public; the secret stays on the library host. Tokens are single-use, so callers remount this
 * widget with a new `key` after a failed submission.
 */
function TurnstileWidget({ onToken }: { onToken: (token: string | null) => void }) {
  const ref = useRef<HTMLDivElement>(null)
  const siteKey = useStore((s) => (s as unknown as { turnstileSiteKey?: string | null }).turnstileSiteKey ?? null)
  useEffect(() => {
    if (!siteKey) return
    let alive = true
    let widgetId: string | number | null = null
    const render = () => {
      if (!alive || !ref.current) return
      const turnstile = (window as unknown as { turnstile?: { render: (el: HTMLElement, opts: Record<string, unknown>) => string | number; remove?: (id: string | number) => void } }).turnstile
      if (!turnstile) return
      widgetId = turnstile.render(ref.current, {
        sitekey: siteKey,
        theme: document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark' : 'light',
        callback: (token: string) => onToken(token),
        'expired-callback': () => onToken(null),
        'error-callback': () => onToken(null),
      })
    }
    const w = window as unknown as { turnstile?: { render: unknown } }
    if (w.turnstile) render()
    else {
      let script = document.querySelector('script[data-babel-turnstile]') as HTMLScriptElement | null
      if (!script) {
        script = document.createElement('script')
        script.src = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit'
        script.async = true
        script.defer = true
        script.setAttribute('data-babel-turnstile', '')
        document.head.appendChild(script)
      }
      script.addEventListener('load', render, { once: true })
    }
    return () => {
      alive = false
      if (widgetId !== null) { try { w.turnstile?.render; (window as any).turnstile?.remove?.(widgetId) } catch { /* already gone */ } }
    }
  }, [siteKey]) // eslint-disable-line react-hooks/exhaustive-deps
  if (!siteKey) return null
  return <div className="ac-turnstile-live"><div ref={ref} /><p className="fld__hint">Protected by Cloudflare Turnstile.</p></div>
}

function AccessFrame({ children, className = '' }: { children: ReactNode; className?: string }) {
  return <div className={`ac-screen ${className}`}>{children}</div>
}

export function VisitorHome() {
  // Operator decision #1: visitors cannot search, browse or use any library feature.
  // The only actions are requesting an invitation or signing in.
  return (
    <AccessFrame className="ac-home">
      <PageHead label={AC.home.label} title={AC.home.title} lead={AC.home.lead} />
      <div className="ac-home-prompts">
        <Panel className="ac-prompt" title={AC.home.inviteTitle}>
          <p>{AC.home.inviteText}</p>
          <A className="ac-prompt-link" to="/waitlist">{AC.home.inviteAction}</A>
        </Panel>
        <Panel className="ac-prompt" title={AC.home.memberTitle}>
          <p>{AC.home.memberText}</p>
          <A className="ac-prompt-link" to="/login">{AC.home.memberAction}</A>
        </Panel>
      </div>
    </AccessFrame>
  )
}

function PublicResult({ item }: { item: Item }) {
  const authors = item.meta.authors.length ? item.meta.authors.join(' · ') : AC.home.unknownAuthor
  const format = item.file.ext ? item.file.ext.toUpperCase() : AC.home.formatLabel
  return (
    <li className="ac-result">
      {/* The same generated cover as My uploads and the item page (was a bare "·" marker). */}
      <span className="ac-result__cover">
        <Monogram title={item.meta.title} hue={item.coverHue} size={40} />
      </span>
      <div className="ac-result__body">
        <div className="ac-result__topline">
          <span className="chip ac-result__kind">{item.kind === 'book' ? AC.home.book : AC.home.journal}</span>
          <span className="ac-result__format">{format}</span>
        </div>
        <A className="ac-result__title" to={`/item/${item.id}`}>{item.meta.title}</A>
        <p className="ac-result__by">{authors}</p>
        <div className="ac-result__meta">
          {item.meta.year !== null && <span>{item.meta.year}</span>}
          <span>{item.meta.language || AC.home.languageUnknown}</span>
          {item.meta.journalName && <span>{item.meta.journalName}</span>}
        </div>
      </div>
    </li>
  )
}

type WaitState = 'form' | 'received' | 'verification' | 'ratelimited'
type WaitErrors = Partial<Record<'displayName' | 'email' | 'desiredUsername' | 'consent', string>>

export function Waitlist() {
  const route = useRoute()
  const [displayName, setDisplayName] = useState('')
  const [email, setEmail] = useState('')
  const [desiredUsername, setDesiredUsername] = useState('')
  const [note, setNote] = useState('')
  const [consent, setConsent] = useState(false)
  const [honeypot, setHoneypot] = useState('')
  const [errors, setErrors] = useState<WaitErrors>({})
  const [formError, setFormError] = useState<string | null>(null)
  const [state, setState] = useState<WaitState>('form')
  const [turnstileToken, setTurnstileToken] = useState<string | null>(null)
  const [turnstileRound, setTurnstileRound] = useState(0)

  function validate() {
    const next: WaitErrors = {}
    if (!displayName.trim()) next.displayName = AC.waitlist.displayNameRequired
    else if (displayName.trim().length < 2) next.displayName = AC.waitlist.displayNameShort
    if (!email.trim()) next.email = AC.waitlist.emailRequired
    else if (!/^\S+@\S+\.\S+$/.test(email.trim())) next.email = AC.waitlist.emailInvalid
    if (!desiredUsername.trim()) next.desiredUsername = AC.waitlist.usernameRequired
    else if (!/^[a-z0-9_]{3,32}$/i.test(desiredUsername.trim())) next.desiredUsername = AC.waitlist.usernameInvalid
    if (!consent) next.consent = AC.waitlist.consentRequired
    setErrors(next)
    if (Object.keys(next).length) {
      setFormError(AC.waitlist.formError)
      return false
    }
    setFormError(null)
    return true
  }

  async function submit() {
    if (!validate()) throw new Error('validation')
    if (honeypot) {
      setState('received')
      return
    }
    if (route.query.get('demo') === 'ratelimited') {
      setState('ratelimited')
      setFormError(AC.waitlist.rateLimited)
      throw new Error('rate-limited')
    }
    let result: { verificationSent: boolean }
    try {
      result = await actions.submitWaitlist({ displayName, email, desiredUsername, note, turnstile_token: turnstileToken })
    } catch (caught) {
      setFormError((caught as Error).message || AC.waitlist.formError)
      setTurnstileToken(null)
      setTurnstileRound((n) => n + 1)
      throw caught
    }
    setState(result.verificationSent ? 'verification' : 'received')
  }

  if (state === 'received' || state === 'verification') {
    const title = state === 'verification' ? AC.waitlist.verificationTitle : AC.waitlist.receivedTitle
    const text = state === 'verification' ? AC.waitlist.verificationText : fill(AC.waitlist.receivedText, { email: email.trim() })
    return (
      <AccessFrame>
        <Narrow>
          <PageHead label={AC.waitlist.label} title={title} lead={text} />
          <Panel className="ac-confirm-panel">
            <div className="ac-confirm-mark" aria-hidden>{AC.waitlist.confirmationMark}</div>
            <A className="ac-prompt-link" to="/">{AC.waitlist.back}</A>
          </Panel>
        </Narrow>
      </AccessFrame>
    )
  }

  return (
    <AccessFrame>
      <Narrow>
        <PageHead label={AC.waitlist.label} title={AC.waitlist.title} lead={AC.waitlist.lead} />
        <Panel className="ac-form-panel">
          <form className="ac-form" noValidate onSubmit={(event: FormEvent) => { event.preventDefault(); void submit() }}>
            {formError && <Notice tone="crit" title={formError}>{AC.waitlist.formError}</Notice>}
            <TextField label={AC.waitlist.displayName} name="display-name" value={displayName} onChange={(value) => { setDisplayName(value); setErrors((old) => ({ ...old, displayName: undefined })) }} error={errors.displayName} required autoComplete="name" />
            <TextField label={AC.waitlist.email} name="email" value={email} onChange={(value) => { setEmail(value); setErrors((old) => ({ ...old, email: undefined })) }} error={errors.email} required type="email" autoComplete="email" />
            <TextField label={AC.waitlist.desiredUsername} name="desired-username" value={desiredUsername} onChange={(value) => { setDesiredUsername(value); setErrors((old) => ({ ...old, desiredUsername: undefined })) }} error={errors.desiredUsername} required autoComplete="username" />
            <TextArea label={AC.waitlist.note} name="note" value={note} onChange={setNote} optional hint={AC.waitlist.noteHint} rows={3} maxLength={400} />
            <div className={errors.consent ? 'ac-consent ac-consent--error' : 'ac-consent'}>
              <Checkbox checked={consent} onChange={(checked) => { setConsent(checked); setErrors((old) => ({ ...old, consent: undefined })) }} label={AC.waitlist.consent} description={AC.waitlist.consentHint} />
              {errors.consent && <p className="fld__error" role="alert">{errors.consent}</p>}
            </div>
            <TurnstileWidget key={turnstileRound} onToken={setTurnstileToken} />
            <label className="ac-honeypot" aria-hidden>
              <span>{AC.waitlist.honeypotLabel}</span>
              <input tabIndex={-1} autoComplete="off" value={honeypot} onChange={(event) => setHoneypot(event.target.value)} />
            </label>
            <div className="ac-form-actions">
              <GlassActionButton type="submit" size="lg" material="tinted" className="ac-primary-action" pendingLabel={AC.waitlist.sending} successLabel={AC.waitlist.sent} errorLabel={AC.waitlist.request} onAction={submit}>
                {AC.waitlist.request}
              </GlassActionButton>
              <A className="quiet-link" to="/login">{AC.waitlist.alreadyApproved}</A>
            </div>
          </form>
        </Panel>
      </Narrow>
    </AccessFrame>
  )
}

export function WaitlistStatus({ token }: { token: string }) {
  const route = useRoute()
  const realToken = route.query.get('token') ?? token
  const isVerify = token === 'verify' || (typeof location !== 'undefined' && location.pathname.replace(/\/+$/, '').endsWith('/verify'))
  const [result, setResult] = useState<{ confirmed: boolean } | null>(null)
  useEffect(() => {
    let alive = true
    const url = isVerify ? `/api/v2/waitlist/verify?token=${encodeURIComponent(realToken)}` : `/api/v2/waitlist/status?token=${encodeURIComponent(realToken)}`
    fetch(url, { credentials: 'same-origin', cache: 'no-store' })
      .then(async (res) => { const data = await res.json().catch(() => ({})); if (alive) setResult({ confirmed: isVerify && res.ok && !!data.verified }) })
      .catch(() => { if (alive) setResult({ confirmed: false }) })
    return () => { alive = false }
  }, [isVerify, realToken])
  const confirmed = result ? result.confirmed : isVerify
  return (
    <AccessFrame>
      <Narrow>
        <PageHead label={AC.status.label} title={confirmed ? AC.status.confirmedTitle : AC.status.waitingTitle} lead={confirmed ? AC.status.confirmedText : AC.status.waitingText} />
        <Panel className="ac-confirm-panel">
          <A className="ac-prompt-link" to="/">{AC.status.back}</A>
          <A className="quiet-link" to="/login">{AC.status.signIn}</A>
        </Panel>
      </Narrow>
    </AccessFrame>
  )
}

export function Login() {
  const route = useRoute()
  const [identifier, setIdentifier] = useState('')
  const [password, setPassword] = useState('')
  const [visible, setVisible] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [turnstileToken, setTurnstileToken] = useState<string | null>(null)
  const [turnstileRound, setTurnstileRound] = useState(0)

  async function submit() {
    if (!identifier.trim() || !password) {
      setError(AC.login.required)
      throw new Error('validation')
    }
    setError(null)
    const result = await actions.signIn(identifier, password, turnstileToken)
    if (!result.ok) {
      setError(result.error && /verification/i.test(result.error) ? result.error : AC.login.invalid)
      setTurnstileToken(null)
      setTurnstileRound((n) => n + 1)
      throw new Error('credentials')
    }
    const fallback = result.role === 'admin' ? '/admin' : '/me'
    navigate(safeNext(route.query.get('next'), fallback), { replace: true })
  }

  return (
    <AccessFrame>
      <Narrow>
        <PageHead label={AC.login.label} title={AC.login.title} lead={AC.login.lead} />
        {route.query.get('reason') === 'expired' && <Notice tone="info" title={AC.login.expired} />}
        <Panel className="ac-form-panel">
          <form className="ac-form" noValidate onSubmit={(event: FormEvent) => { event.preventDefault(); void submit() }}>
            {error && <Notice tone="crit" title={error} />}
            <TextField label={AC.login.identifier} name="identifier" value={identifier} onChange={setIdentifier} placeholder={AC.login.identifierPlaceholder} autoComplete="username" required />
            <TextField label={AC.login.password} name="password" value={password} onChange={setPassword} type={visible ? 'text' : 'password'} autoComplete="current-password" required end={<PasswordEnd visible={visible} onToggle={() => setVisible((v) => !v)} show={AC.login.show} hide={AC.login.hide} />} />
            <div className="ac-form-links"><A className="quiet-link" to="/forgot-password">{AC.login.forgot}</A></div>
            <TurnstileWidget key={turnstileRound} onToken={setTurnstileToken} />
            <div className="ac-form-actions">
              <GlassActionButton type="submit" size="lg" material="tinted" className="ac-primary-action" pendingLabel={AC.login.signingIn} successLabel={AC.login.signedIn} errorLabel={AC.login.tryAgain} onAction={submit}>
                {AC.login.signIn}
              </GlassActionButton>
            </div>
            <div className="ac-join-line"><span>{AC.login.newHere}</span><A className="quiet-link" to="/waitlist">{AC.login.requestInvite}</A></div>
            {import.meta.env.MODE !== 'live' && <><p className="ac-prototype-hint">{AC.login.prototypeHint}</p><p className="ac-prototype-hint">{AC.login.suspendedHint}</p></>}
          </form>
        </Panel>
      </Narrow>
    </AccessFrame>
  )
}

export function ForgotPassword() {
  const [identifier, setIdentifier] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [sent, setSent] = useState(false)
  const [turnstileToken, setTurnstileToken] = useState<string | null>(null)
  const [turnstileRound, setTurnstileRound] = useState(0)

  async function submit() {
    if (!identifier.trim()) {
      setError(AC.forgot.required)
      throw new Error('validation')
    }
    setError(null)
    try {
      await actions.requestPasswordReset(identifier, turnstileToken)
    } catch (caught) {
      setError((caught as Error).message)
      setTurnstileToken(null)
      setTurnstileRound((n) => n + 1)
      throw caught
    }
    setSent(true)
  }

  if (sent) {
    return (
      <AccessFrame>
        <Narrow>
          <PageHead label={AC.forgot.label} title={AC.forgot.confirmationTitle} lead={AC.forgot.confirmationText} />
          <Panel className="ac-confirm-panel"><A className="ac-prompt-link" to="/login">{AC.forgot.back}</A></Panel>
        </Narrow>
      </AccessFrame>
    )
  }

  return (
    <AccessFrame>
      <Narrow>
        <PageHead label={AC.forgot.label} title={AC.forgot.title} lead={AC.forgot.lead} />
        <Panel className="ac-form-panel">
          <form className="ac-form" noValidate onSubmit={(event: FormEvent) => { event.preventDefault(); void submit() }}>
            {error && <Notice tone="crit" title={error} />}
            <TextField label={AC.forgot.identifier} name="identifier" value={identifier} onChange={setIdentifier} placeholder={AC.forgot.placeholder} autoComplete="username" required />
            <TurnstileWidget key={turnstileRound} onToken={setTurnstileToken} />
            <div className="ac-form-actions">
              <GlassActionButton type="submit" size="lg" material="tinted" className="ac-primary-action" pendingLabel={AC.forgot.sending} successLabel={AC.forgot.sent} onAction={submit}>{AC.forgot.send}</GlassActionButton>
              <A className="quiet-link" to="/login">{AC.forgot.back}</A>
            </div>
          </form>
        </Panel>
      </Narrow>
    </AccessFrame>
  )
}

export function ResetPassword() {
  const route = useRoute()
  const token = route.query.get('token') ?? ''
  const valid = token.length > 0
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [visible, setVisible] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function submit() {
    if (password.length < 12) {
      setError(AC.reset.weak)
      throw new Error('weak-password')
    }
    if (password !== confirm) {
      setError(AC.reset.mismatch)
      throw new Error('mismatch')
    }
    setError(null)
    const result = await actions.resetPassword(token, password)
    if (!result.ok) {
      setError(AC.reset.invalidText)
      throw new Error('invalid-token')
    }
    toast.success(AC.reset.successToast)
    navigate('/login', { replace: true })
  }

  if (!valid) return <InvalidAccess label={AC.reset.label} title={AC.reset.invalidTitle} text={AC.reset.invalidText} action={AC.reset.invalidAction} to="/forgot-password" />

  return (
    <AccessFrame>
      <Narrow>
        <PageHead label={AC.reset.label} title={AC.reset.title} lead={AC.reset.lead} />
        <Panel className="ac-form-panel">
          <form className="ac-form" noValidate onSubmit={(event: FormEvent) => { event.preventDefault(); void submit() }}>
            {error && <Notice tone="crit" title={error} />}
            <TextField label={AC.reset.newPassword} name="new-password" value={password} onChange={setPassword} type={visible ? 'text' : 'password'} autoComplete="new-password" required end={<PasswordEnd visible={visible} onToggle={() => setVisible((v) => !v)} show={AC.reset.show} hide={AC.reset.hide} />} />
            <PasswordMeter value={password} />
            <TextField label={AC.reset.confirmPassword} name="confirm-password" value={confirm} onChange={setConfirm} type={visible ? 'text' : 'password'} autoComplete="new-password" required />
            <div className="ac-form-actions"><GlassActionButton type="submit" size="lg" material="tinted" className="ac-primary-action" pendingLabel={AC.reset.saving} successLabel={AC.reset.saved} onAction={submit}>{AC.reset.save}</GlassActionButton><A className="quiet-link" to="/login">{AC.reset.back}</A></div>
          </form>
        </Panel>
      </Narrow>
    </AccessFrame>
  )
}

export function Register() {
  const route = useRoute()
  const token = route.query.get('token') ?? ''
  const [invitation, setInvitation] = useState<{ state: 'valid'; email: string; desiredUsername: string; displayName: string } | { state: 'invalid' } | null>(null)
  const [username, setUsername] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [visible, setVisible] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const available = username.length > 0 && actions.usernameAvailable(username)

  useEffect(() => {
    let alive = true
    void actions.checkInvitation(token).then((result) => {
      if (!alive) return
      setInvitation(result)
      if (result.state === 'valid') { setUsername(result.desiredUsername); setDisplayName(result.displayName) }
    })
    return () => { alive = false }
  }, [token])

  async function submit() {
    if (!invitation || invitation.state !== 'valid') throw new Error('invalid-token')
    if (!available) {
      setError(username ? AC.register.usernameTaken : AC.register.usernameInvalid)
      throw new Error('username')
    }
    if (password.length < 12) {
      setError(AC.register.weak)
      throw new Error('weak-password')
    }
    if (password !== confirm) {
      setError(AC.register.mismatch)
      throw new Error('mismatch')
    }
    if (!displayName.trim()) {
      setError(AC.register.required)
      throw new Error('required')
    }
    setError(null)
    const result = await actions.register(token, { username, displayName, password })
    if (!result.ok) {
      setError(result.error === 'username_taken' ? AC.register.usernameTaken : result.error === 'weak_password' ? AC.register.weak : AC.register.invalidText)
      throw new Error(result.error)
    }
    toast.success(AC.register.welcomeToast)
    navigate('/me', { replace: true })
  }

  if (!invitation) return <AccessFrame><Narrow><PageHead label={AC.register.label} title={AC.register.title} lead={AC.register.lead} /></Narrow></AccessFrame>
  if (invitation.state !== 'valid') return <InvalidAccess label={AC.register.invalidLabel} title={AC.register.invalidTitle} text={AC.register.invalidText} action={AC.register.requestNew} to="/waitlist" secondary={<A className="quiet-link" to="/login">{AC.register.signIn}</A>} />

  return (
    <AccessFrame>
      <Narrow>
        <PageHead label={AC.register.label} title={AC.register.title} lead={AC.register.lead} />
        <Panel className="ac-form-panel">
          <form className="ac-form" noValidate onSubmit={(event: FormEvent) => { event.preventDefault(); void submit() }}>
            <p className="ac-invitation-note">{fill(AC.register.invitedAs, { email: invitation.email })}</p>
            {error && <Notice tone="crit" title={error} />}
            <TextField label={AC.register.username} name="username" value={username} onChange={setUsername} hint={available ? AC.register.usernameAvailable : AC.register.usernameHint} error={username && !available ? AC.register.usernameTaken : undefined} required autoComplete="username" />
            <TextField label={AC.register.displayName} name="display-name" value={displayName} onChange={setDisplayName} required autoComplete="name" />
            <TextField label={AC.register.password} name="password" value={password} onChange={setPassword} type={visible ? 'text' : 'password'} autoComplete="new-password" required end={<PasswordEnd visible={visible} onToggle={() => setVisible((v) => !v)} show={AC.register.show} hide={AC.register.hide} />} />
            <PasswordMeter value={password} />
            <TextField label={AC.register.confirmPassword} name="confirm-password" value={confirm} onChange={setConfirm} type={visible ? 'text' : 'password'} autoComplete="new-password" required />
            <p className="ac-consent-line">{AC.register.consent}</p>
            <div className="ac-form-actions"><GlassActionButton type="submit" size="lg" material="tinted" className="ac-primary-action" pendingLabel={AC.register.creating} successLabel={AC.register.created} onAction={submit}>{AC.register.create}</GlassActionButton></div>
          </form>
        </Panel>
      </Narrow>
    </AccessFrame>
  )
}

function InvalidAccess({ label, title, text, action, to, secondary }: { label: string; title: string; text: string; action: string; to: string; secondary?: ReactNode }) {
  return (
    <AccessFrame>
      <Narrow>
        <PageHead label={label} title={title} lead={text} />
        <Panel className="ac-confirm-panel"><A className="ac-prompt-link" to={to}>{action}</A>{secondary}</Panel>
      </Narrow>
    </AccessFrame>
  )
}

export function NotFound() {
  return (
    <AccessFrame>
      <Narrow>
        <PageHead label={AC.notFound.label} title={AC.notFound.title} lead={AC.notFound.text} />
        <Panel className="ac-confirm-panel"><A className="ac-prompt-link" to="/">{AC.notFound.action}</A></Panel>
      </Narrow>
    </AccessFrame>
  )
}

export function AdminOnly() {
  return (
    <AccessFrame>
      <Narrow>
        <PageHead label={AC.adminOnly.label} title={AC.adminOnly.title} lead={AC.adminOnly.text} />
        <Panel className="ac-confirm-panel"><A className="ac-prompt-link" to="/me">{AC.adminOnly.action}</A></Panel>
      </Narrow>
    </AccessFrame>
  )
}
