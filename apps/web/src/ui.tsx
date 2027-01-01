import {
  Activity,
  AlertCircle,
  ArrowUpRight,
  Check,
  CheckCircle2,
  Circle,
  CircleDashed,
  Clock3,
  Copy,
  LoaderCircle,
  MinusCircle,
  RefreshCcw,
  XCircle,
  type LucideIcon,
} from 'lucide-react'
import { useState, type ReactNode } from 'react'

export const number = (n: number) => n.toLocaleString('en-US')
export const label = (s: string) =>
  s
    .replaceAll('_', ' ')
    .toLowerCase()
    .replace(/^./, (v) => v.toUpperCase())
export const title = (s: string) => s.replaceAll('_', ' ').replace(/\b\w/g, (v) => v.toUpperCase())
export const timestamp = (s: string | null) =>
  s
    ? new Date(s).toLocaleString('en-US', {
        month: 'short',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
        hour12: false,
      })
    : '—'
export const time = (s: string | null) =>
  s ? new Date(s).toLocaleTimeString('en-GB', { hour12: false }) : '—'
export function duration(start: string | null, end: string | null, now?: number) {
  if (!start || (!end && !now)) return '—'
  const ms = Math.max(0, (end ? Date.parse(end) : now!) - Date.parse(start))
  if (ms < 1000) return ms + ' ms'
  if (ms < 60000) return (ms / 1000).toFixed(2) + ' s'
  return Math.floor(ms / 60000) + 'm ' + Math.floor((ms % 60000) / 1000) + 's'
}
export function Status({ state }: { state: string }) {
  const s = state.toUpperCase()
  const [Icon, color] =
    s === 'RUNNING' || s === 'BUSY'
      ? [Activity, 'violet']
      : ['SUCCEEDED', 'COMPLETED', 'AVAILABLE', 'HEALTHY', 'VERIFIED', 'HIT', 'READY_BROKER'].includes(
            s,
          )
        ? [CheckCircle2, 'green']
        : ['RETRY_WAIT', 'QUEUED', 'DRAINING', 'REVOKED', 'INSUFFICIENT'].includes(s)
          ? [Clock3, 'amber']
          : [
                'FAILED',
                'LOST',
                'REJECTED',
                'STALE',
                'TIMED_OUT',
                'UNAVAILABLE',
                'MISSING',
                'QUARANTINED',
                'REVISION_MISMATCH',
              ].includes(s)
            ? [XCircle, 'red']
            : s === 'READY'
              ? [Circle, 'blue']
              : s === 'PENDING' || s === 'CREATED'
                ? [CircleDashed, 'muted']
                : [MinusCircle, 'muted']
  return (
    <span className={'state ' + color}>
      <Icon size={14} />
      {s === 'CREATED' ? 'Draft' : label(s)}
    </span>
  )
}
export function Logo() {
  return (
    <div className="brand">
      <img src="/grid.svg" alt="" />
      InferenceGrid
    </div>
  )
}
export function Mode({ mode }: { mode: string }) {
  return (
    <span className="mode">
      <span className={'pip ' + (mode !== 'test' ? 'violet' : 'muted')} />
      {mode === 'groq' ? 'Groq · GPT-OSS 20B' : mode === 'ollama' ? 'Ollama' : 'Deterministic test'}
    </span>
  )
}
export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>
}
export function Notice({ text, retry }: { text?: string; retry?: () => void }) {
  if (!text) return null
  return (
    <div role="alert" className="notice">
      <AlertCircle size={16} />
      <span>{text}</span>
      {retry && (
        <button onClick={retry}>
          <RefreshCcw />
          Retry
        </button>
      )}
    </div>
  )
}
export function Loading({ error, retry }: { error?: string; retry?: () => void }) {
  return error ? (
    <Notice text={error} retry={retry} />
  ) : (
    <div role="status" className="empty">
      <LoaderCircle className="animate-spin" size={18} />
      Loading…
    </div>
  )
}
export function PageTitle({
  name,
  sub,
  children,
}: {
  name: string
  sub?: ReactNode
  children?: ReactNode
}) {
  return (
    <div className="page-title">
      <div className="min-w-0">
        <h1>{name}</h1>
        {sub && <div className="sub">{sub}</div>}
      </div>
      <div className="actions">{children}</div>
    </div>
  )
}
export function PanelTitle({ name, children }: { name: string; children?: ReactNode }) {
  return (
    <div className="panel-title">
      <h2>{name}</h2>
      {children}
    </div>
  )
}
export function Metric({
  name,
  value,
  icon: Icon,
  detail,
  tone = 'mint',
  href,
}: {
  name: string
  value: ReactNode
  icon: LucideIcon
  detail: ReactNode
  tone?: string
  href?: string
}) {
  const metric = (
    <>
      <div className="metric-head">
        <Icon size={17} className={tone} />
        {name}
        {href && <ArrowUpRight size={14} className="ml-auto" />}
      </div>
      <strong>{value}</strong>
      <div className="muted">{detail}</div>
    </>
  )
  return href ? (
    <a className="panel metric" href={href}>
      {metric}
    </a>
  ) : (
    <div className="panel metric">{metric}</div>
  )
}
export function Field({ name, children }: { name: string; children: ReactNode }) {
  return (
    <label className="field">
      {name}
      {children}
    </label>
  )
}
export function CopyId({ id }: { id: string }) {
  const [copied, set] = useState(false)
  return (
    <button
      className="copy plain mono"
      title={id}
      aria-label="Copy workflow ID"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(id)
          set(true)
          setTimeout(() => set(false), 1500)
        } catch {
          window.prompt('Workflow ID', id)
        }
      }}
    >
      {id.slice(0, 8)}
      {copied ? <Check /> : <Copy />}
    </button>
  )
}
export function Pair({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div className="pair">
      <dt>{name}</dt>
      <dd>{children}</dd>
    </div>
  )
}
export function Json({ value }: { value: unknown }) {
  return <pre>{JSON.stringify(value, null, 2)}</pre>
}
export function Tabs({
  values,
  active,
  pick,
}: {
  values: string[]
  active: string
  pick: (value: string) => void
}) {
  return (
    <nav className="tabs" aria-label="View">
      {values.map((t) => (
        <button key={t} className="plain" aria-pressed={active === t} onClick={() => pick(t)}>
          {t}
        </button>
      ))}
    </nav>
  )
}
