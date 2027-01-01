import { useState } from 'react'
import {
  Activity,
  ArrowRight,
  Box,
  ChartNoAxesColumn,
  CheckCircle2,
  ChevronRight,
  CircleAlert,
  Clock3,
  Cpu,
  Database,
  FileCode2,
  GitFork,
  HardDrive,
  Layers3,
  Plus,
  RefreshCw,
  Search,
  Server,
  Timer,
  Workflow,
} from 'lucide-react'
import { request } from './api'
import { useData } from './data'
import type { Overview, Page, Summary, Worker, Queue, Usage, Model } from './types'
import {
  Metric,
  Mode,
  Status,
  PageTitle,
  PanelTitle,
  Empty,
  Loading,
  Notice,
  number,
  timestamp,
  time,
  label,
} from './ui'

const link = (row: Summary) => '#/' + (row.state === 'CREATED' ? 'studio' : 'workflows') + '/' + row.id
function Refresh({ click }: { click: () => void }) {
  return (
    <button onClick={click} aria-label="Refresh" title="Refresh">
      <RefreshCw />
    </button>
  )
}
function Create() {
  return (
    <a className="button primary" href="#/studio/new">
      <Plus />
      New workflow
    </a>
  )
}
function Template() {
  return (
    <a className="button" href="#/studio/new/review">
      <FileCode2 />
      Repository template
    </a>
  )
}
function Rows({ items }: { items: Summary[] }) {
  if (!items.length)
    return (
      <Empty>
        <Workflow size={25} />
        <span>No matching workflows</span>
      </Empty>
    )
  return (
    <div className="scroll">
      <table>
        <thead>
          <tr>
            <th>Workflow</th>
            <th>Status</th>
            <th>Provider</th>
            <th>Created</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {items.map((w) => (
            <tr key={w.id} className="clickable" onClick={() => (location.hash = link(w))}>
              <td>
                <a className="row-title" href={link(w)}>
                  <span className="tile">
                    <GitFork size={16} />
                  </span>
                  <span>
                    <strong>{w.name}</strong>
                    <small className="mono muted">{w.id.slice(0, 8)}</small>
                  </span>
                </a>
              </td>
              <td>
                <Status state={w.state} />
              </td>
              <td>
                <Mode mode={w.provider_mode} />
              </td>
              <td className="muted">{timestamp(w.created_at)}</td>
              <td>
                <ChevronRight className="muted" size={16} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
function Trends({ counts }: { counts: Overview['daily_starts'] }) {
  const values = Object.entries(counts),
    max = Math.max(...Object.values(counts))
  if (!max)
    return (
      <Empty>
        <ChartNoAxesColumn size={25} />
        No workflow starts in the last seven days
      </Empty>
    )
  return (
    <div className="bars">
      {values.map(([date, n]) => (
        <div key={date} title={date + ' · ' + n + ' started'}>
          <div className="bar-track">
            <div style={{ height: (n / max) * 80 + '%' }}>
              <span>{n}</span>
            </div>
          </div>
          <small>
            {new Date(date).toLocaleDateString('en-US', { weekday: 'short', timeZone: 'UTC' })}
          </small>
        </div>
      ))}
    </div>
  )
}
export function Home({ operator }: { operator: boolean }) {
  const info = useData('overview', () => request<Overview>('/overview'), 15000)
  const list = useData('latest', () => request<Page<Summary>>('/workflows?limit=6'), 15000)
  const fleet = useData(
    operator && info.value?.backend === 'distributed' ? 'queue' : null,
    () => request<Queue>('/metrics/queues'),
    15000,
  )
  const data = info.value,
    q = fleet.value
  if (!data) return <Loading {...info} retry={info.refresh} />
  const { workflows: w, tasks: t } = data
  const active = (w.RUNNING || 0) + (w.QUEUED || 0) + (w.CANCELLING || 0)
  const success = t.SUCCEEDED || 0,
    failed = t.FAILED || 0,
    total = Object.values(t).reduce((n, v) => n + v, 0)
  return (
    <>
      <PageTitle name="Overview" sub={'Your workspace · ' + label(data.backend) + ' execution'}>
        <Refresh
          click={() => {
            info.refresh()
            fleet.refresh()
            list.refresh()
          }}
        />
        <Create />
      </PageTitle>
      <Notice text={info.error || fleet.error || list.error} />
      <div className="metrics">
        <Metric
          name="Active workflows"
          value={active}
          icon={Activity}
          detail={number(w.QUEUED || 0) + ' queued'}
          href="#/workflows"
        />
        <Metric
          name="Completed"
          value={number(w.COMPLETED || 0)}
          icon={CheckCircle2}
          tone="blue"
          detail={number(w.FAILED || 0) + ' failed'}
          href="#/workflows"
        />
        <Metric
          name="Inference requests"
          value={number(data.calls)}
          icon={Cpu}
          tone="violet"
          detail={number(data.charged) + ' tokens charged'}
          href="#/inference"
        />
        <Metric
          name="Available workers"
          value={q?.available ?? '—'}
          icon={Server}
          tone="amber"
          detail={
            q
              ? q.backlog == null
                ? 'Broker unavailable'
                : q.backlog +
                  ' queued · ' +
                  q.available_slots +
                  (q.available_slots === 1 ? ' free slot' : ' free slots')
              : data.backend === 'serverless'
                ? 'Serverless execution'
                : !operator
                  ? 'Operator access required'
                  : data.backend === 'local'
                    ? 'Local execution'
                    : 'Checking fleet…'
          }
          href="#/workers"
        />
      </div>
      {!Object.keys(w).length && (
        <div className="panel welcome">
          <div className="tile">
            <GitFork />
          </div>
          <div className="grow">
            <h2>Run your first repository review</h2>
            <p>Start with a six-task graph that checks the bundled fixture.</p>
          </div>
          <Template />
        </div>
      )}
      <div className="overview-panels">
        <section className="panel">
          <PanelTitle name="Workflow starts">
            <span className="muted">Last 7 days · UTC</span>
          </PanelTitle>
          <Trends counts={data.daily_starts} />
        </section>
        <section className="panel">
          <PanelTitle name="Task outcomes">
            <span className="muted">All time</span>
          </PanelTitle>
          <div className="outcomes">
            <div
              className="outcome-ring"
              style={{
                background: total
                  ? `conic-gradient(var(--mint) 0 ${(success / total) * 100}%,var(--red) 0 ${((success + failed) / total) * 100}%,var(--line) 0)`
                  : 'var(--line)',
              }}
            >
              <div>
                <strong>{number(total)}</strong>
                <span>Tasks</span>
              </div>
            </div>
            <div className="grow">
              {[
                ['Succeeded', success, 'mint'],
                ['Failed', failed, 'red'],
                ['Other states', total - success - failed, 'muted'],
              ].map(([name, count, tone]) => (
                <div key={name} className="legend">
                  <span className={'pip ' + tone} />
                  {name}
                  <b>{count}</b>
                </div>
              ))}
            </div>
          </div>
        </section>
      </div>
      <section className="panel">
        <PanelTitle name="Recent workflows">
          <a href="#/workflows" className="text-link">
            View all <ArrowRight size={14} />
          </a>
        </PanelTitle>
        {list.value ? <Rows items={list.value.items} /> : <Loading error={list.error} />}
      </section>
    </>
  )
}

export function History() {
  const [state, set] = useState(''),
    [stack, change] = useState<string[]>([]),
    [search, filter] = useState('')
  const cursor = stack.at(-1)
  const path =
    '/workflows?limit=20' +
    (state ? '&state=' + state : '') +
    (cursor ? '&cursor=' + encodeURIComponent(cursor) : '')
  const list = useData(path, () => request<Page<Summary>>(path), 12000)
  const next = list.value?.next_cursor
  return (
    <>
      <PageTitle name="Workflows" sub="Drafts and execution history">
        <Template />
        <Create />
      </PageTitle>
      <section className="panel">
        <div className="toolbar">
          <label className="search">
            <Search size={15} />
            <input
              type="search"
              aria-label="Filter this page"
              placeholder="Filter this page…"
              value={search}
              onChange={(e) => filter(e.target.value)}
            />
          </label>
          <select
            aria-label="Workflow state"
            value={state}
            onChange={(e) => {
              set(e.target.value)
              change([])
            }}
          >
            <option value="">All states</option>
            {['CREATED', 'QUEUED', 'RUNNING', 'CANCELLING', 'COMPLETED', 'FAILED', 'CANCELLED'].map(
              (s) => (
                <option key={s} value={s}>
                  {s === 'CREATED' ? 'Draft' : label(s)}
                </option>
              ),
            )}
          </select>
          <Refresh click={list.refresh} />
        </div>
        <Notice text={list.error} retry={list.refresh} />
        {list.value ? (
          <Rows
            items={list.value.items.filter((w) =>
              (w.name + w.id).toLowerCase().includes(search.toLowerCase()),
            )}
          />
        ) : (
          !list.error && <Loading />
        )}
        <div className="toolbar justify-end">
          <button disabled={!stack.length} onClick={() => change(stack.slice(0, -1))}>
            Previous
          </button>
          Page {stack.length + 1}
          <button disabled={!next} onClick={() => next && change([...stack, next])}>
            Next
          </button>
        </div>
      </section>
    </>
  )
}
function Restricted() {
  return (
    <Empty>
      <Server size={24} />
      Infrastructure metrics require an operator account.
      <a className="text-link" href="#/workflows">
        View your workflow activity <ArrowRight size={14} />
      </a>
    </Empty>
  )
}
export function Fleet({ operator }: { operator: boolean }) {
  const data = useData(
    operator ? 'workers' : null,
    async () => {
      const info = await request<Overview>('/overview')
      if (info.backend !== 'distributed') return null
      const [workers, queue] = await Promise.all([
        request<Worker[]>('/workers'),
        request<Queue>('/metrics/queues'),
      ])
      return { workers, queue }
    },
    5000,
  )
  const q = data.value?.queue,
    workers = data.value?.workers || []
  return (
    <>
      <PageTitle
        name="Workers & queue"
        sub={
          operator ? 'Distributed execution pool · Refreshes every 5 s' : 'Distributed execution pool'
        }
      >
        {operator && <Refresh click={data.refresh} />}
      </PageTitle>
      {!operator ? (
        <Restricted />
      ) : data.value === null ? (
        <Empty>Worker and queue metrics require the distributed backend.</Empty>
      ) : !q ? (
        <Loading error={data.error} retry={data.refresh} />
      ) : (
        <>
          <Notice
            text={
              data.error ||
              (q.broker !== 'ready' ? 'Broker unavailable. Queue depth is unknown.' : undefined)
            }
          />
          <div className="metrics">
            <Metric
              icon={Server}
              name="Available workers"
              value={q.available}
              detail={q.busy + ' busy'}
            />
            <Metric
              icon={Layers3}
              tone="violet"
              name="Active tasks"
              value={q.active_slots}
              detail={q.available_slots + (q.available_slots === 1 ? ' free slot' : ' free slots')}
            />
            <Metric
              icon={Database}
              name="Queue backlog"
              tone="blue"
              value={q.backlog ?? '—'}
              detail={q.outbox_backlog + ' open dispatches'}
            />
            <Metric
              icon={Clock3}
              name="Pending deliveries"
              value={q.pending ?? '—'}
              tone="amber"
              detail={'Broker ' + q.broker}
            />
          </div>
          <section className="panel">
            <PanelTitle name="Worker pool">
              <span className="muted">{workers.length} registered</span>
            </PanelTitle>
            {workers.length ? (
              <div className="scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Worker</th>
                      <th>State</th>
                      <th>Capacity</th>
                      <th>Last heartbeat</th>
                      <th>Protocol</th>
                    </tr>
                  </thead>
                  <tbody>
                    {workers.map((w) => (
                      <tr key={w.id}>
                        <td>
                          <strong>{w.name}</strong>
                          <small className="mono muted">{w.id.slice(0, 8)}</small>
                        </td>
                        <td>
                          <Status state={w.state} />
                        </td>
                        <td>
                          <div className="slots">
                            {Array.from({ length: w.capacity }, (_, i) => (
                              <i key={i} className={i < w.active ? 'filled' : ''} />
                            ))}
                            {w.active} / {w.capacity}
                          </div>
                        </td>
                        <td title={w.heartbeat_at}>
                          {time(w.heartbeat_at)} ·{' '}
                          {Math.max(0, Math.round((Date.now() - Date.parse(w.heartbeat_at)) / 1000))}s
                          ago
                        </td>
                        <td className="mono">{w.protocol}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <Empty>Waiting for workers to register</Empty>
            )}
          </section>
          <section className="panel">
            <PanelTitle name="Delivery history">
              <span className="muted">Pool lifetime</span>
            </PanelTitle>
            <div className="summary-grid">
              {[
                ['Reclaimed deliveries', q.reclaimed_deliveries],
                ['Replacement generations', q.reclaimed_tasks],
                ['Lease expirations', q.lease_expirations],
                ['Dispatch failures', q.dispatch_failures],
                ['Duplicates', q.duplicates],
              ].map(([k, v]) => (
                <div key={k}>
                  <small>{k}</small>
                  <strong>{v}</strong>
                </div>
              ))}
            </div>
          </section>
        </>
      )}
    </>
  )
}
export function Models({ operator }: { operator: boolean }) {
  const data = useData(
    operator ? 'models' : null,
    async () => {
      const [models, usage] = await Promise.all([
        request<Model[]>('/models'),
        request<Usage[]>('/metrics/inference'),
      ])
      return { models, usage }
    },
    15000,
  )
  const models = data.value?.models || [],
    usage = data.value?.usage || []
  const sum = (key: 'requests' | 'charged' | 'failures' | 'hits') =>
    usage.reduce((v, r) => v + r[key], 0)
  const requests = sum('requests'),
    max = Math.max(...usage.map((u) => u.requests), 1)
  return (
    <>
      <PageTitle name="Inference" sub="Model registry and cumulative provider usage">
        {operator && <Refresh click={data.refresh} />}
      </PageTitle>
      {!operator ? (
        <>
          <Restricted />
          <p className="sub">
            Open a workflow’s Inference tab to see your routing decisions, failures and token usage.
          </p>
        </>
      ) : !data.value ? (
        <Loading error={data.error} retry={data.refresh} />
      ) : (
        <>
          <Notice text={data.error} />
          <div className="metrics">
            <Metric
              icon={Cpu}
              name="Requests"
              value={number(requests)}
              detail="Includes hits and rejections"
            />
            <Metric
              icon={Box}
              name="Tokens charged"
              tone="violet"
              value={number(sum('charged'))}
              detail="Includes conservative charges"
            />
            <Metric
              icon={HardDrive}
              tone="blue"
              name="Cache hit rate"
              value={requests ? ((100 * sum('hits')) / requests).toFixed(1) + '%' : '—'}
              detail={sum('hits') + ' of ' + requests + ' requests'}
            />
            <Metric
              icon={CircleAlert}
              name="Failures"
              value={sum('failures')}
              detail="All recorded errors"
              tone="amber"
            />
          </div>
          <section className="panel">
            <PanelTitle name="Model registry">
              <span className="muted">
                {models.filter((m) => m.health === 'healthy').length} healthy
              </span>
            </PanelTitle>
            {models.length ? (
              models.map(({ model: m, health }) => (
                <div className="model-row" key={m.name}>
                  <span className="tile">
                    <Cpu size={19} />
                  </span>
                  <div className="grow">
                    <strong>{m.name}</strong>
                    <small className="mono muted" title={m.version}>
                      {m.version.slice(0, 12)}
                    </small>
                  </div>
                  <Mode mode={m.provider} />
                  <span>{m.capabilities.join(' · ')}</span>
                  <span>{number(m.context)} context</span>
                  <span>{m.memory_mib} MiB</span>
                  <Status state={health} />
                </div>
              ))
            ) : (
              <Empty>No models registered. Deterministic workflows remain available.</Empty>
            )}
          </section>
          <section className="panel">
            <PanelTitle name="Usage by revision">
              <Timer size={16} />
            </PanelTitle>
            {usage.length ? (
              <div className="scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Provider / model</th>
                      <th>Requests</th>
                      <th>Mean latency</th>
                      <th>Tokens</th>
                      <th>Cache hits</th>
                      <th>Failures</th>
                    </tr>
                  </thead>
                  <tbody>
                    {usage.map((m) => (
                      <tr key={m.mode + m.model + m.version}>
                        <td>
                          <strong>{m.model || 'No eligible model'}</strong>
                          <small className="muted">
                            {m.mode === 'test' ? 'Simulated' : m.mode === 'groq' ? 'Groq' : 'Ollama'} ·{' '}
                            {m.version?.slice(0, 10) || 'Unrouted'}
                          </small>
                        </td>
                        <td>
                          <div className="usage-bar">
                            <span>
                              <i style={{ width: (m.requests / max) * 100 + '%' }} />
                            </span>
                            {m.requests}
                          </div>
                        </td>
                        <td>
                          {m.mean_latency_ms === null ? '—' : m.mean_latency_ms.toFixed(1) + ' ms'}
                        </td>
                        <td>{number(m.charged)}</td>
                        <td>{m.hits}</td>
                        <td>{m.failures}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <Empty>No inference calls recorded.</Empty>
            )}
          </section>
          <a className="text-link" href="#/workflows">
            Inspect routing and provider errors by workflow <ArrowRight size={15} />
          </a>
        </>
      )}
    </>
  )
}
