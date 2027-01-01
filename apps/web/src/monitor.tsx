import { hosted } from './hosted'
import { useState, useEffect } from 'react'
import {
  Activity,
  ArrowRight,
  CheckCircle2,
  CircleHelp,
  Clock3,
  FileCheck2,
  FileText,
  MessagesSquare,
  RotateCcw,
  Square,
  TriangleAlert,
} from 'lucide-react'
import { request, describe, keyed } from './api'
import { useData, useNow } from './data'
import { terminal } from './events'
import { useLive } from './live'
import { Canvas, RoleIcon } from './canvas'
import { role } from './graph'
import type {
  Attempt,
  Agent,
  Task,
  Entry,
  Call,
  Detail,
  Finding,
  Letter,
  Report,
  Verdict,
  Worker,
} from './types'
import {
  CopyId,
  duration,
  Empty,
  Json,
  label,
  Loading,
  Mode,
  Notice,
  number,
  Pair,
  PanelTitle,
  Status,
  Tabs,
  time,
  timestamp,
  title,
} from './ui'

function Evidence({ items, verdicts = [] }: { items: Finding[]; verdicts?: Verdict[] }) {
  return (
    <div>
      {items.map((f) => {
        const verdict = verdicts.find((v) => v.finding_id === f.id),
          e = f.evidence
        return (
          <div className="finding" key={f.id}>
            <strong>{f.claim}</strong>
            {verdict && (
              <div className="verdict">
                <Status state={verdict.status} />
                {label(verdict.reason)}
              </div>
            )}
            {e && (
              <details>
                <summary>
                  <FileText size={14} />
                  {e.path} · L{e.start_line}
                  {e.end_line !== e.start_line ? '–' + e.end_line : ''}
                </summary>
                <p>{e.observation}</p>
                <small className="mono muted">SHA-256 {e.file_digest}</small>
              </details>
            )}
          </div>
        )
      })}
    </div>
  )
}

function Inspector({
  task,
  tasks,
  path,
  pick,
  now,
  workers,
}: {
  task: Task
  tasks: Task[]
  path: string
  pick: (id: string) => void
  now: number
  workers: Worker[]
}) {
  const [tab, select] = useState('Details')
  const agent = useData(task.agent_id, () => request<Agent>('/agents/' + task.agent_id))
  const attempts = useData(
    task.attempts ? task.id + '-' + task.state + task.attempts : null,
    async () =>
      (await request<{ items: Attempt[] }>(path + '/tasks/' + task.id + '/attempts?limit=100')).items,
  )
  const last = attempts.value?.at(-1),
    kind = role(task.capability)
  const worker = (a: Attempt) =>
    a.worker_id
      ? workers.find((w) => w.id === a.worker_id)?.name || a.worker_id.slice(0, 8)
      : hosted
        ? 'Vercel Function'
        : 'Local supervisor'
  return (
    <aside className="panel inspector">
      <PanelTitle name="Task inspector">
        <select
          className="task-picker"
          aria-label="Inspect task"
          value={task.id}
          onChange={(e) => pick(e.target.value)}
        >
          {tasks.map((t) => (
            <option key={t.id} value={t.id}>
              {title(t.node_key)}
            </option>
          ))}
        </select>
      </PanelTitle>
      <div className="identity">
        <RoleIcon kind={kind} />
        <div>
          <h3>{title(task.node_key)}</h3>
          <Status state={task.state} />
        </div>
      </div>
      <Tabs values={['Details', 'Attempts', 'Result']} active={tab} pick={select} />
      <div className="inspector-body">
        <Notice text={attempts.error || agent.error} />
        {task.error_code && (
          <div className="failure">
            {label(task.error_code)}
            {task.retry_at && ' · Retry at ' + time(task.retry_at)}
          </div>
        )}
        {tab === 'Details' ? (
          <>
            <dl>
              <Pair name="Task ID">
                <span className="mono" title={task.id}>
                  {task.id.slice(0, 8)}
                </span>
              </Pair>
              <Pair name="Assigned agent">{agent.value?.name || task.agent_id.slice(0, 8)}</Pair>
              <Pair name="Capability">
                <span className="mono">{task.capability}</span>
              </Pair>
              <Pair name="Worker">
                <span title={last?.worker_id || ''}>{last ? worker(last) : '—'}</span>
              </Pair>
              <Pair name="Duration">
                {duration(
                  task.started_at,
                  task.finished_at,
                  task.state === 'RUNNING' ? now : undefined,
                )}
              </Pair>
              <Pair name="Attempts">{task.attempts}</Pair>
              <Pair name="Priority">{task.priority}</Pair>
            </dl>
            <div className="divider" />
            <h4>Dependencies</h4>
            {task.dependencies.length ? (
              task.dependencies.map((id) => {
                const t = tasks.find((t) => t.id === id)
                return (
                  <button className="prereq" key={id} onClick={() => pick(id)}>
                    {t ? title(t.node_key) : id.slice(0, 8)}
                    {t && <Status state={t.state} />}
                  </button>
                )
              })
            ) : (
              <p>No prerequisites</p>
            )}
          </>
        ) : tab === 'Attempts' ? (
          attempts.value?.length ? (
            attempts.value.map((a) => (
              <div className="attempt" key={a.id}>
                <h3>
                  Attempt {a.ordinal} <Status state={a.state} />
                </h3>
                <p>
                  {worker(a)} · {duration(a.started_at, a.finished_at, now)}
                </p>
                <small>
                  Generation {a.generation} · {time(a.started_at)}
                </small>
                {a.error_code && (
                  <p className="amber">
                    {a.failure_class} · {label(a.error_code)}
                  </p>
                )}
                {a.stop_reason && <p>{label(a.stop_reason)}</p>}
              </div>
            ))
          ) : (
            <Empty>No attempts yet</Empty>
          )
        ) : task.result ? (
          <>
            {task.result.output.findings && <Evidence items={task.result.output.findings} />}
            <Json value={task.result} />
          </>
        ) : (
          <Empty>No accepted result</Empty>
        )}
      </div>
    </aside>
  )
}

function Timeline({ events, tasks, workers }: { events: Entry[]; tasks: Task[]; workers: Worker[] }) {
  const [filter, set] = useState('All events')
  const rows = events
    .filter(
      (e) =>
        filter === 'All events' ||
        (filter === 'Agent messages'
          ? e.kind.startsWith('agent.')
          : filter === 'Leases'
            ? e.kind.startsWith('lease.')
            : e.kind.startsWith('task.')),
    )
    .reverse()
  return (
    <section className="panel">
      <PanelTitle name="Execution timeline">
        <select aria-label="Filter timeline" value={filter} onChange={(e) => set(e.target.value)}>
          {['All events', 'Tasks', 'Agent messages', 'Leases'].map((k) => (
            <option key={k}>{k}</option>
          ))}
        </select>
      </PanelTitle>
      <div className="timeline">
        {rows.length ? (
          rows.map((e) => {
            const t = tasks.find((t) => t.id === e.data.task_id)
            const worker = workers.find((w) => w.id === e.data.worker_id)
            const extra =
              worker?.name || String(e.data.error_code || e.data.worker_id || e.data.failure_code || '')
            const agent = e.kind.startsWith('agent.')
            return (
              <details key={e.seq}>
                <summary>
                  <span className="mono muted" title={e.created_at}>
                    {time(e.created_at)}
                  </span>
                  {agent ? (
                    <MessagesSquare size={15} className="violet" />
                  ) : (
                    <Activity size={15} className={e.kind.includes('failed') ? 'red' : 'mint'} />
                  )}
                  <span>{label(e.kind.replaceAll('.', ' '))}</span>
                  <span className="muted truncate">
                    {t ? title(t.node_key) : 'Workflow'}
                    {extra ? ' · ' + extra : ''}
                  </span>
                  <span className="mono muted">#{e.seq}</span>
                </summary>
                <Json value={e.data} />
              </details>
            )
          })
        ) : (
          <Empty>No events in this view</Empty>
        )}
      </div>
    </section>
  )
}
function Calls({ items, tasks }: { items: Call[]; tasks: Task[] }) {
  if (!items.length)
    return (
      <div className="panel">
        <Empty>No model requests recorded. Rule-based tasks do not consume tokens.</Empty>
      </div>
    )
  return (
    <section className="panel">
      <PanelTitle name="Routing decisions">
        <span className="muted">
          {items.length} requests · {items.filter((c) => c.cache_status === 'HIT').length} hits
        </span>
      </PanelTitle>
      {items.map((c) => (
        <details className="call" key={c.id}>
          <summary>
            <div>
              <strong>{title(tasks.find((t) => t.id === c.task_id)?.node_key || c.capability)}</strong>
              <small className="muted">
                {c.model || 'Unrouted'} ·{' '}
                {c.mode === 'test' ? 'Simulated' : c.mode === 'groq' ? 'Groq' : 'Ollama'}
              </small>
            </div>
            <Status state={c.state} />
            <span>{c.latency_ms} ms</span>
            <span>{c.charged} tokens</span>
            <span>Cache · {label(c.cache_status)}</span>
            <ArrowRight size={14} />
          </summary>
          <div className="call-body">
            <dl>
              <Pair name="Policy">{c.policy}</Pair>
              <Pair name="Capability">{c.capability}</Pair>
              <Pair name="Usage">
                {c.usage} · {c.input_tokens ?? '—'} in / {c.output_tokens ?? '—'} out
              </Pair>
              <Pair name="Revision">
                <span className="mono">{c.version ?? '—'}</span>
              </Pair>
              {Object.entries(c.routing).map(([model, why]) => (
                <Pair key={model} name={model}>
                  {label(why)}
                </Pair>
              ))}
            </dl>
          </div>
        </details>
      ))}
      {items
        .filter((c) => c.error_code)
        .map((c) => (
          <div className="failure" key={c.id}>
            {c.model || 'Unrouted'} · {label(c.error_code!)}
          </div>
        ))}
    </section>
  )
}
function Recovery({
  events,
  path,
  tasks,
  state,
}: {
  events: Entry[]
  path: string
  tasks: Task[]
  state: string
}) {
  const data = useData(
    path + state + events.filter((e) => e.kind === 'task.dead_lettered').length,
    () => request<Letter[]>(path + '/dead-letters'),
  )
  const history = events.filter(
    (e) => e.kind.startsWith('retry.') || e.kind === 'workflow.recovered' || e.kind === 'lease.expired',
  )
  const waiting = tasks.filter((t) => t.retry_at)
  const [error, warn] = useState(''),
    [busy, set] = useState(false)
  async function redeliver(t: string) {
    if (!confirm('Create a new draft of the entire graph? The original workflow stays unchanged.'))
      return
    set(true)
    try {
      const draft = await request<Detail>(
        path + '/dead-letters/' + t + '/redelivery-draft',
        'POST',
        undefined,
        keyed('draft-' + t),
      )
      location.hash = '#/studio/' + draft.id
    } catch (e) {
      warn(describe(e))
    } finally {
      set(false)
    }
  }
  return (
    <>
      <Notice text={error} />
      <section className="panel">
        <PanelTitle name="Retry & recovery history" />
        {waiting.map((t) => (
          <div key={t.id} className="failure">
            {t.node_key} · Retry scheduled {time(t.retry_at)}
          </div>
        ))}
        {!history.length && !waiting.length ? (
          <Empty>No retries or recoveries recorded.</Empty>
        ) : (
          history.map((e) => (
            <div className="recovery-row" key={e.seq}>
              <RotateCcw size={16} className="violet" />
              <span className="mono">{time(e.created_at)}</span>
              <strong>{label(e.kind.replace('.', ' '))}</strong>
              <span>{tasks.find((t) => t.id === e.data.task_id)?.node_key}</span>
              <span className="muted">
                {e.kind === 'workflow.recovered'
                  ? e.data.duration_ms + ' ms · ' + e.data.preserved + ' preserved'
                  : e.kind === 'retry.started'
                    ? e.data.wait_ms + ' ms wait'
                    : String(e.data.error_code || '') +
                      (e.data.delay_ms ? ' · ' + e.data.delay_ms + ' ms delay' : '')}
              </span>
            </div>
          ))
        )}
      </section>
      <section className="panel">
        <PanelTitle name="Dead letters" />
        {!data.value ? (
          <Loading error={data.error} retry={data.refresh} />
        ) : data.value.length ? (
          data.value.map((l) => (
            <div className="letter" key={l.task_id}>
              <h3>
                {title(l.node_key)} <span className="red">{label(l.error_code)}</span>
              </h3>
              <p>
                {label(l.failure_class)}
                {label(l.reason) !== label(l.failure_class) && ' · ' + label(l.reason)} ·{' '}
                {timestamp(l.failed_at)}
              </p>
              {l.attempts.map((a) => (
                <div key={a.id} className="attempt">
                  Attempt {a.ordinal} · {time(a.started_at)} · {a.error_code} <Status state={a.state} />
                </div>
              ))}
              {state === 'FAILED' && ['REASSIGNMENT_LIMIT', 'ATTEMPT_LIMIT'].includes(l.reason) && (
                <button disabled={busy} onClick={() => redeliver(l.task_id)}>
                  Create redelivery draft
                </button>
              )}
            </div>
          ))
        ) : (
          <Empty>No terminal task failures</Empty>
        )}
      </section>
    </>
  )
}
function FinalReport({ path, tasks }: { path: string; tasks: Task[] }) {
  const result = useData(path, () => request<{ report: Report | null }>(path + '/results'))
  if (!result.value) return <Loading error={result.error} retry={result.refresh} />
  const { report } = result.value
  if (!report)
    return (
      <Empty>This graph completed without a synthesis task. Select a task to inspect its result.</Empty>
    )
  const verdicts = tasks.flatMap((t) => t.result?.output.decisions || [])
  return (
    <section className="panel report">
      <PanelTitle name="Repository intelligence report">
        <FileCheck2 className="mint" size={20} />
      </PanelTitle>
      <div className="report-summary">
        <span>Evidence checked by deterministic rules</span>
        <span className="mono muted" title={report.snapshot_id}>
          Snapshot {report.snapshot_id.slice(0, 12)}
        </span>
      </div>
      <div className="findings">
        <section>
          <h3 className="mint">
            <CheckCircle2 size={17} />
            Verified · {report.verified.length}
          </h3>
          <Evidence items={report.verified} verdicts={verdicts} />
        </section>
        <section>
          <h3 className="amber">
            <CircleHelp size={17} />
            Unresolved · {report.unresolved.length}
          </h3>
          <Evidence items={report.unresolved} verdicts={verdicts} />
        </section>
      </div>
    </section>
  )
}

export default function Monitor({ id, operator }: { id: string; operator: boolean }) {
  const path = '/workflows/' + id
  const [tab, select] = useState('Monitor'),
    [selected, pick] = useState(''),
    [error, warn] = useState(''),
    [busy, set] = useState(false)
  const data = useData(path, async () => {
    const [row, tasks, calls] = await Promise.all([
      request<Detail>(path),
      request<{ items: Task[] }>(path + '/tasks?limit=100'),
      request<Call[]>(path + '/inference'),
    ])
    return { row, tasks: tasks.items, calls }
  })
  const live = useLive(path, data.refresh)
  const { refresh } = data
  const phase = data.value?.row.state
  const deadline = data.value?.row.deadline
  useEffect(() => {
    if (!hosted || !deadline || (phase !== 'QUEUED' && phase !== 'RUNNING')) return
    // The server atomically claims queued work. A late call only closes expired attempts.
    const drive = () => {
      void request(path + '/execute', 'POST')
        .then(refresh)
        .catch((e) => warn(describe(e)))
    }
    if (phase === 'QUEUED') drive()
    const timer = window.setTimeout(drive, Math.max(1000, Date.parse(deadline) - Date.now() + 1500))
    return () => clearTimeout(timer)
  }, [phase, deadline, path, refresh])
  const fleet = useData(operator ? 'names' : null, async () =>
    (await request<{ backend: string }>('/overview')).backend === 'distributed'
      ? request<Worker[]>('/workers')
      : [],
  )
  const now = useNow(!terminal(data.value?.row.state || ''))
  if (!data.value) return <Loading error={data.error} retry={data.refresh} />
  const { row, tasks, calls } = data.value
  const ended = terminal(row.state),
    success = row.counts_by_state.SUCCEEDED || 0
  const ordered = [...tasks].sort((a, b) => a.node_key.localeCompare(b.node_key))
  const current =
    tasks.find((t) => t.id === selected) ||
    ordered.find((t) => ['RUNNING', 'FAILED', 'RETRY_WAIT'].includes(t.state)) ||
    ordered.find((t) => role(t.capability) === 'analysis') ||
    ordered[0]
  async function cancel() {
    if (!confirm('Cancel this workflow? Accepted results will be preserved.')) return
    set(true)
    warn('')
    try {
      await request(path + '/cancel', 'POST')
      data.refresh()
    } catch (e) {
      warn(describe(e))
    } finally {
      set(false)
    }
  }
  if (row.state === 'CREATED')
    return (
      <a className="button" href={'#/studio/' + id}>
        Edit this draft
      </a>
    )
  return (
    <>
      <div className="page-title">
        <div className="min-w-0">
          <div className="heading">
            <h1>{row.name}</h1>
            <Status state={row.state} />
          </div>
          <div className="sub">
            <CopyId id={id} />
            <Mode mode={row.provider_mode} />
            <span>
              <Clock3 size={14} />
              {duration(row.queued_at, row.finished_at, now)}
            </span>
            <span>
              {success} / {tasks.length} succeeded
            </span>
            <span>
              {number(row.tokens_used)} tokens
              {row.tokens_reserved ? ' · ' + row.tokens_reserved + ' reserved' : ''}
            </span>
          </div>
        </div>
        <div className="actions">
          {!ended && (
            <button className="danger" onClick={cancel} disabled={busy || row.state === 'CANCELLING'}>
              <Square />
              Cancel workflow
            </button>
          )}
          {row.state === 'COMPLETED' && tab !== 'Report' && (
            <button className="primary" onClick={() => select('Report')}>
              <FileText />
              View report
            </button>
          )}
        </div>
      </div>
      <Notice text={data.error || error} retry={data.error ? data.refresh : undefined} />
      {row.error_code && (
        <div className="failure">
          <TriangleAlert size={16} />
          {label(row.error_code)}{' '}
          <button className="plain" onClick={() => select('Recovery')}>
            Inspect recovery
          </button>
        </div>
      )}
      <div className="view-nav">
        <Tabs
          values={[
            'Monitor',
            'Inference',
            'Recovery',
            ...(row.state === 'COMPLETED' ? ['Report'] : []),
          ]}
          active={tab}
          pick={select}
        />
        <span
          className={
            'stream ' + (live.state === 'Live' ? 'mint' : live.state === 'Recorded' ? 'muted' : 'amber')
          }
        >
          <i className="pip" />
          {live.state}
        </span>
      </div>
      {tab === 'Monitor' ? (
        <>
          {current && (
            <div className="workbench">
              <Canvas
                items={ordered.map((t) => ({
                  key: t.id,
                  capability: t.capability,
                  state: t.state,
                  note: duration(t.started_at, t.finished_at, t.state === 'RUNNING' ? now : undefined),
                  name: t.node_key,
                }))}
                edges={tasks.flatMap((t) => t.dependencies.map((p) => ({ parent: p, child: t.id })))}
                selected={current.id}
                pick={pick}
              />
              <Inspector
                key={current.id}
                task={current}
                tasks={tasks}
                path={path}
                pick={pick}
                now={now}
                workers={fleet.value || []}
              />
            </div>
          )}
          <Timeline events={live.events} tasks={tasks} workers={fleet.value || []} />
        </>
      ) : tab === 'Inference' ? (
        <Calls items={calls} tasks={tasks} />
      ) : tab === 'Recovery' ? (
        <Recovery path={path} events={live.events} tasks={tasks} state={row.state} />
      ) : (
        <FinalReport path={path} tasks={tasks} />
      )}
    </>
  )
}
