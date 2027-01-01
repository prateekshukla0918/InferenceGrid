import { useState, useEffect, lazy, Suspense, type FormEvent } from 'react'
import { hosted } from './hosted'
import { createRoot } from 'react-dom/client'
import {
  ArrowRight,
  ChevronRight,
  PanelsTopLeft,
  GitFork,
  LayoutGrid,
  Server,
  Cpu,
  Menu,
  X,
  LogOut,
  ShieldCheck,
  Workflow,
} from 'lucide-react'
import { describe, Failure, request, setSession } from './api'
import type { Session } from './types'
import { Field, Loading, Logo, Notice } from './ui'
import { Home, History, Fleet, Models } from './pages'
import '@fontsource-variable/geist'
import '@xyflow/react/dist/style.css'
import './style.css'

const Studio = lazy(() => import('./studio'))
const Monitor = lazy(() => import('./monitor'))
const nav = [
  { key: 'overview', text: 'Overview', icon: LayoutGrid },
  { key: 'workflows', text: 'Workflows', icon: Workflow },
  { key: 'studio', text: 'Workflow Studio', icon: GitFork },
  { key: 'workers', text: 'Workers & queue', icon: Server },
  { key: 'inference', text: 'Inference', icon: Cpu },
].filter((item) => !hosted || item.key !== 'workers')
function Auth({ login, expired }: { login: (s: Session) => void; expired: boolean }) {
  const [creating, toggle] = useState(false),
    [busy, run] = useState(false),
    [error, setError] = useState('')
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const data = Object.fromEntries(new FormData(e.currentTarget))
    run(true)
    setError('')
    try {
      if (creating) await request('/auth/register', 'POST', data)
      login(await request<Session>('/auth/login', 'POST', data))
    } catch (e) {
      setError(
        e instanceof Failure && e.code === 'EMAIL_TAKEN'
          ? 'This address is unavailable. Try signing in.'
          : describe(e),
      )
    } finally {
      run(false)
    }
  }
  return (
    <main className="gate">
      <div className="gate-art">
        <Logo />
        <div className="art-body">
          <svg viewBox="0 0 520 244" fill="none" aria-hidden="true">
            <g stroke="currentColor" strokeWidth="1.6">
              {[32, 122, 212].map((y) => (
                <path
                  key={y}
                  d={`M60 122 C150 122 120 ${y} 210 ${y} H240 C320 ${y} 300 122 378 122 H475`}
                />
              ))}
            </g>
            {[
              [60, 122],
              [220, 32],
              [220, 122],
              [220, 212],
              [378, 122],
              [475, 122],
            ].map(([x, y], i) => (
              <g key={i} transform={`translate(${x} ${y})`}>
                <rect
                  x="-22"
                  y="-22"
                  width="44"
                  height="44"
                  rx="11"
                  fill="#161c21"
                  stroke={i === 4 ? '#b29afc' : '#3c6663'}
                />
                <rect
                  width="14"
                  height="14"
                  x="-7"
                  y="-7"
                  rx="4"
                  fill={i === 4 ? '#b29afc' : '#53debf'}
                />
              </g>
            ))}
          </svg>
          <h1>
            From task graph
            <br />
            to verified result.
          </h1>
          <p>Plan agent work, follow workflow progress and inspect the evidence behind each finding.</p>
        </div>
      </div>
      <form onSubmit={submit} className="auth">
        <Logo />
        <h1>{creating ? 'Create an account' : 'Sign in'}</h1>
        <p>
          {creating ? 'Set up your InferenceGrid workspace.' : 'Access your InferenceGrid workspace.'}
        </p>
        {expired && <p className="amber">Your session expired. Sign in again.</p>}
        <Field name="Email address">
          <input
            required
            type="email"
            name="email"
            autoComplete="email"
            placeholder="you@example.com"
          />
        </Field>
        <Field name="Password">
          <input
            required
            type="password"
            minLength={12}
            maxLength={128}
            name="password"
            placeholder="At least 12 characters"
            autoComplete={creating ? 'new-password' : 'current-password'}
          />
        </Field>
        <Notice text={error} />
        <button className="primary" disabled={busy}>
          {busy ? 'Please wait…' : creating ? 'Create account' : 'Sign in'}
          <ArrowRight />
        </button>
        {hosted ? (
          <p>Invite-only serverless workspace · Groq inference</p>
        ) : (
          <div className="muted text-center">
            {creating ? 'Already registered?' : 'New to InferenceGrid?'}{' '}
            <button
              type="button"
              className="plain mint"
              disabled={busy}
              onClick={() => {
                toggle(!creating)
                setError('')
              }}
            >
              {creating ? 'Sign in' : 'Create account'}
            </button>
          </div>
        )}
      </form>
    </main>
  )
}

function Workspace({ session, exit }: { session: Session; exit: () => void }) {
  const [route, go] = useState(location.hash),
    [open, show] = useState(false),
    [error, warn] = useState('')
  const [key, id, preset] = route.replace(/^#\/?/, '').split('/')
  const operator = session.user.role === 'operator'
  const page = nav.find((n) => n.key === key) ?? nav[0]
  useEffect(() => {
    function move() {
      go(location.hash)
      show(false)
      window.scrollTo(0, 0)
    }
    function close(e: KeyboardEvent) {
      if (e.key === 'Escape') show(false)
    }
    window.addEventListener('hashchange', move)
    window.addEventListener('keydown', close)
    return () => {
      window.removeEventListener('hashchange', move)
      window.removeEventListener('keydown', close)
    }
  }, [])
  useEffect(() => {
    document.title = page.text + ' · InferenceGrid'
  }, [page])
  const valid = !id || /^[a-f0-9-]{36}$/.test(id) || id === 'new'
  return (
    <div className={'workspace ' + (open ? 'open' : '')}>
      {open && <button className="veil" aria-label="Close navigation" onClick={() => show(false)} />}
      <aside className="sidebar">
        <a href="#/overview" onClick={() => show(false)}>
          <Logo />
        </a>
        <nav aria-label="Main">
          {nav.map(({ key, text, icon: Icon }, i) => (
            <div key={key}>
              {(i === 0 || i === 3) && (
                <div className="eyebrow">{i === 0 ? 'Workspace' : 'Infrastructure'}</div>
              )}
              <a
                aria-current={key === page.key ? 'page' : undefined}
                href={'#/' + key}
                onClick={() => show(false)}
              >
                <Icon size={17} />
                {text}
              </a>
            </div>
          ))}
        </nav>
        <div className="side-footer">
          <div className="account">
            <span className="avatar">{session.user.email[0].toUpperCase()}</span>
            <div className="min-w-0">
              <strong className="block truncate" title={session.user.email}>
                {session.user.email}
              </strong>
              <span className="muted capitalize">{session.user.role}</span>
            </div>
          </div>
          <button
            className="plain"
            onClick={async () => {
              try {
                await request('/auth/logout', 'POST')
                exit()
              } catch (e) {
                warn(describe(e))
              }
            }}
          >
            <LogOut />
            Sign out
          </button>
        </div>
      </aside>
      <div className="shell">
        <header className="top">
          <button className="plain mobile" aria-label="Menu" onClick={() => show(!open)}>
            {open ? <X /> : <Menu />}
          </button>
          <PanelsTopLeft size={16} className="desktop" />
          <span className="desktop">Workspace</span>
          <ChevronRight size={14} className="desktop" />
          <a href={'#/' + page.key}>{page.text}</a>
          {id && (
            <>
              <ChevronRight size={14} />
              <span className="mono">{id === 'new' ? 'New' : id.slice(0, 8)}</span>
            </>
          )}
          <span className="ml-auto flex gap-2 items-center">
            <ShieldCheck size={15} />
            <span className="capitalize">{session.user.role}</span>
          </span>
        </header>
        <main className="page" key={route}>
          <Notice text={error} />
          <Suspense fallback={<Loading />}>
            {!valid ? (
              <Notice text="Invalid workflow address." />
            ) : key === 'studio' ? (
              <Studio id={id === 'new' ? undefined : id} template={preset === 'review'} />
            ) : key === 'workflows' ? (
              id ? (
                <Monitor id={id} operator={operator} />
              ) : (
                <History />
              )
            ) : key === 'workers' ? (
              <Fleet operator={operator} />
            ) : key === 'inference' ? (
              <Models operator={operator} />
            ) : (
              <Home operator={operator} />
            )}
          </Suspense>
        </main>
      </div>
    </div>
  )
}

function App() {
  const [current, update] = useState<Session | null>(),
    [expired, mark] = useState(false),
    [error, warn] = useState(''),
    [reload, retry] = useState(0)
  function login(s: Session | null) {
    setSession(s)
    update(s)
    mark(false)
  }
  useEffect(() => {
    let live = true
    const lose = () => {
      update(null)
      mark(true)
    }
    window.addEventListener('session-expired', lose)
    request<Session>('/auth/me')
      .then((s) => {
        if (live) login(s)
      })
      .catch((e) => {
        if (live) {
          if (e instanceof Failure && e.status === 401) login(null)
          else warn(describe(e))
        }
      })
    return () => {
      live = false
      window.removeEventListener('session-expired', lose)
    }
  }, [reload])
  useEffect(() => {
    if (current) {
      const timer = window.setTimeout(
        () => {
          setSession(null)
          update(null)
          mark(true)
        },
        Math.max(0, Date.parse(current.expires_at) - Date.now()),
      )
      return () => clearTimeout(timer)
    }
  }, [current])
  if (current === undefined)
    return (
      <main className="page">
        <Loading
          error={error}
          retry={() => {
            warn('')
            retry(reload + 1)
          }}
        />
      </main>
    )
  return current ? (
    <Workspace
      session={current}
      exit={() => {
        location.hash = '#/overview'
        login(null)
      }}
    />
  ) : (
    <Auth login={login} expired={expired} />
  )
}
createRoot(document.getElementById('root')!).render(<App />)
