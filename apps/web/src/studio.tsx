import { hosted } from './hosted'
import { useState, useEffect, useRef } from 'react'
import { Check, FileCode2, Play, Plus, Save, Settings2, Trash2, X } from 'lucide-react'
import { allPages, describe, Failure, keyed, request } from './api'
import { useData } from './data'
import {
  blank,
  check,
  connect,
  registration,
  remove,
  rename,
  review,
  role,
  roles,
  spec,
  topics,
  usable,
} from './graph'
import type { Agent, Detail, Draft, Graph, Role, Spec } from './types'
import { Canvas, RoleIcon } from './canvas'
import { Empty, Field, Loading, Notice, PanelTitle, title } from './ui'

const kinds = Object.keys(roles) as Role[]
async function ensure(list: Agent[], kind: Role) {
  const existing = list.find((a) => a.role === kind)
  if (existing) return existing
  const data = registration(kind)
  const created = await request<Agent>('/agents', 'POST', {
    ...data,
    name: data.name + ' ' + crypto.randomUUID().slice(0, 6),
  })
  list.push(created)
  return created
}
async function template(list: Agent[]) {
  const agents = {} as Record<Role, Agent>
  for (const kind of kinds) agents[kind] = await ensure(list, kind)
  return { ...blank(), name: 'Repository intelligence', graph: review(agents) }
}
async function load(id?: string, useTemplate?: boolean) {
  const agents = (await allPages<Agent>('/agents')).filter(usable)
  if (id) {
    const row = await request<Detail>('/workflows/' + id)
    if (row.state !== 'CREATED')
      throw new Error('This workflow has already left the draft state. Open it from Workflows.')
    const { name, graph, limits, provider_mode, failure_policy } = row
    return { draft: { name, graph, limits, provider_mode, failure_policy }, agents, row }
  }
  return { draft: useTemplate ? await template(agents) : blank(), agents, row: undefined }
}
export default function Studio({ id, template }: { id?: string; template: boolean }) {
  const data = useData('draft' + id + template, () => load(id, template))
  return data.value ? (
    <Editor initial={data.value} />
  ) : (
    <Loading error={data.error} retry={data.refresh} />
  )
}
function Editor({ initial }: { initial: Awaited<ReturnType<typeof load>> }) {
  const [draft, set] = useState<Draft>(initial.draft),
    [agents, catalog] = useState(initial.agents)
  const [selected, pick] = useState(draft.graph.nodes[0]?.key || ''),
    [kind, choose] = useState<Role>('analysis')
  const [saved, store] = useState(initial.row),
    [dirty, change] = useState(!initial.row),
    [busy, run] = useState(false)
  const [error, warn] = useState(''),
    [note, notify] = useState(''),
    [conflict, stale] = useState(false)
  const createKey = useRef(crypto.randomUUID()),
    startKey = useRef(crypto.randomUUID())
  const { graph: g, limits } = draft
  const task = g.nodes.find((n) => n.key === selected)
  useEffect(() => {
    if (!dirty || !g.nodes.length) return
    const guard = (e: BeforeUnloadEvent) => e.preventDefault()
    function leave(e: MouseEvent) {
      if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey)
        return
      const link = e.target instanceof Element ? e.target.closest('a[href^="#/"]') : null
      if (
        link &&
        link.getAttribute('href') !== location.hash &&
        !confirm('Leave the studio and discard unsaved changes?')
      )
        e.preventDefault()
    }
    window.addEventListener('beforeunload', guard)
    document.addEventListener('click', leave)
    return () => {
      window.removeEventListener('beforeunload', guard)
      document.removeEventListener('click', leave)
    }
  }, [dirty, g.nodes.length])
  function edit(part: Partial<Draft>) {
    set({ ...draft, ...part })
    change(true)
    warn('')
    notify('')
  }
  function graph(graph: Graph) {
    edit({ graph })
  }
  function patch(part: Partial<Spec>) {
    graph({ ...g, nodes: g.nodes.map((n) => (n.key === selected ? { ...n, ...part } : n)) })
  }
  function attempt(fn: () => void) {
    try {
      fn()
    } catch (e) {
      warn(describe(e))
    }
  }
  function connectNodes(a: string, b: string) {
    attempt(() => graph(connect(g, a, b)))
  }
  function cut(parent: string, child: string) {
    graph({ ...g, edges: g.edges.filter((e) => e.parent !== parent || e.child !== child) })
  }
  async function act(fn: () => Promise<unknown>) {
    if (busy) return
    run(true)
    warn('')
    notify('')
    try {
      await fn()
    } catch (e) {
      warn(describe(e))
      if (e instanceof Failure && e.status === 412) stale(true)
    } finally {
      run(false)
    }
  }
  async function add() {
    const list = [...agents]
    const a = await ensure(list, kind)
    catalog(list)
    let key: string = kind,
      i = 1
    while (g.nodes.some((n) => n.key === key)) key = kind + '_' + ++i
    graph({ ...g, nodes: [...g.nodes, spec(a, key)] })
    pick(key)
  }
  async function validate() {
    check(draft)
    await request('/workflows/validate', 'POST', draft)
    notify('Valid workflow · ' + g.nodes.length + ' tasks')
  }
  async function save() {
    if (!dirty && saved) {
      notify('Draft is up to date')
      return saved
    }
    if (!draft.name.trim() || !g.nodes.length)
      throw new Error('Name the workflow and add a task before saving.')
    const row = await (saved
      ? request<Detail>('/workflows/' + saved.id, 'PATCH', draft, {
          'If-Match': '"' + saved.revision + '"',
        })
      : request<Detail>('/workflows', 'POST', draft, keyed(createKey.current)))
    store(row)
    change(false)
    notify('Saved · revision ' + row.revision)
    return row
  }
  async function start() {
    await validate()
    const row = await save()
    await request(
      '/workflows/' + row.id + '/start',
      'POST',
      undefined,
      keyed(startKey.current, row.revision),
    )
    location.hash = '#/workflows/' + row.id
  }
  const group = task && role(task.capability),
    assignee = agents.find((a) => a.id === task?.agent_id)
  const prereqs = g.edges.filter((e) => e.child === selected)
  return (
    <>
      <div className="page-title">
        <div className="min-w-0">
          <input
            className="name-input"
            aria-label="Workflow name"
            value={draft.name}
            maxLength={100}
            onChange={(e) => edit({ name: e.target.value })}
            disabled={busy}
          />
          <div className="sub">
            {dirty ? 'Unsaved draft' : 'Saved draft · revision ' + saved?.revision}
            {note && <span className="mint">{note}</span>}
          </div>
        </div>
        <div className="actions">
          <button disabled={busy} onClick={() => act(validate)}>
            <Check />
            Validate
          </button>
          <button
            disabled={busy || conflict}
            onClick={() =>
              act(async () => {
                const row = await save()
                location.hash = '#/studio/' + row.id
              })
            }
          >
            <Save />
            Save draft
          </button>
          <button disabled={busy || conflict} className="primary" onClick={() => act(start)}>
            <Play />
            Run workflow
          </button>
        </div>
      </div>
      <Notice text={error} />
      {conflict && (
        <button onClick={() => location.reload()}>Reload latest draft and discard edits</button>
      )}
      <fieldset disabled={busy} className="editor">
        <div className="toolbar panel">
          <select
            aria-label="New task role"
            value={kind}
            onChange={(e) => choose(e.target.value as Role)}
          >
            {kinds.map((k) => (
              <option key={k} value={k}>
                {roles[k].name}
              </option>
            ))}
          </select>
          <button onClick={() => act(add)} disabled={g.nodes.length >= 32}>
            <Plus />
            Add task
          </button>
          <button
            onClick={() =>
              act(async () => {
                if (
                  g.nodes.length &&
                  !confirm('Replace the current graph with the repository template?')
                )
                  return
                const list = [...agents]
                const demo = await template(list)
                catalog(list)
                edit(demo)
                pick('plan')
              })
            }
          >
            <FileCode2 />
            Repository template
          </button>
          <button className={'ml-auto ' + (!task ? 'selected-button' : '')} onClick={() => pick('')}>
            <Settings2 />
            Run settings
          </button>
        </div>
        <div className="workbench">
          <Canvas
            items={g.nodes.map((n) => ({ ...n, note: 'P' + n.priority }))}
            edges={g.edges}
            selected={selected}
            pick={pick}
            add={busy ? undefined : connectNodes}
            cut={busy ? undefined : (e) => cut(e.parent, e.child)}
          />
          <aside className="panel inspector">
            {task && group ? (
              <>
                <PanelTitle name="Task settings">
                  <button
                    className="plain red"
                    aria-label="Remove task"
                    onClick={() => {
                      graph(remove(g, selected))
                      pick('')
                    }}
                  >
                    <Trash2 />
                  </button>
                </PanelTitle>
                <div className="fields" key={selected}>
                  <div className="identity">
                    <RoleIcon kind={group} />
                    <h3>{roles[group].name}</h3>
                  </div>
                  <Field name="Task key">
                    <input
                      defaultValue={selected}
                      maxLength={64}
                      onBlur={(e) => {
                        const key = e.currentTarget.value
                        if (key !== selected) {
                          e.currentTarget.value = selected
                          attempt(() => {
                            graph(rename(g, selected, key))
                            pick(key)
                          })
                        }
                      }}
                    />
                  </Field>
                  <Field name="Agent">
                    <select
                      value={task.agent_id}
                      onChange={(e) =>
                        patch({ agent_id: e.target.value, capability: roles[group].skill })
                      }
                    >
                      {!assignee && <option value={task.agent_id}>Unavailable revision</option>}
                      {agents
                        .filter((a) => a.role === group)
                        .map((a) => (
                          <option key={a.id} value={a.id}>
                            {a.name}
                          </option>
                        ))}
                    </select>
                  </Field>
                  <Field name="Capability">
                    <select
                      value={task.capability}
                      onChange={(e) => patch({ capability: e.target.value })}
                    >
                      {assignee?.capabilities.map((c) => (
                        <option key={c.capability}>{c.capability}</option>
                      ))}
                    </select>
                  </Field>
                  {group === 'planner' && (
                    <Field name="Review question">
                      <textarea
                        maxLength={256}
                        value={task.input.question || ''}
                        onChange={(e) => patch({ input: { ...task.input, question: e.target.value } })}
                      />
                    </Field>
                  )}
                  {group === 'analysis' && (
                    <>
                      <Field name="Analysis topic">
                        <select
                          value={task.input.topic || ''}
                          onChange={(e) =>
                            patch({ input: { ...task.input, topic: e.target.value || undefined } })
                          }
                        >
                          <option value="">General</option>
                          {topics.map((t) => (
                            <option value={t} key={t}>
                              {title(t)}
                            </option>
                          ))}
                        </select>
                      </Field>
                      <Field name="Hypothesis (optional)">
                        <input
                          value={task.input.claim || ''}
                          maxLength={256}
                          placeholder="Default fixture claim"
                          onChange={(e) =>
                            patch({ input: { ...task.input, claim: e.target.value || undefined } })
                          }
                        />
                      </Field>
                    </>
                  )}
                  <div className="grid grid-cols-2 gap-3">
                    {(['priority', 'timeout_seconds'] as const).map((k) => (
                      <Field key={k} name={k === 'priority' ? 'Priority (0–100)' : 'Timeout (s)'}>
                        <input
                          type="number"
                          value={task[k]}
                          min={k === 'priority' ? 0 : 1}
                          max={k === 'priority' ? 100 : 120}
                          onChange={(e) => patch({ [k]: Number(e.target.value) })}
                        />
                      </Field>
                    ))}
                  </div>
                  <Field name="Dependencies">
                    <select
                      value=""
                      onChange={(e) => {
                        if (e.target.value) connectNodes(e.target.value, selected)
                      }}
                    >
                      <option value="">Add prerequisite…</option>
                      {g.nodes
                        .filter((n) => n.key !== selected && !prereqs.some((e) => e.parent === n.key))
                        .map((n) => (
                          <option key={n.key}>{n.key}</option>
                        ))}
                    </select>
                  </Field>
                  {prereqs.map((e) => (
                    <div key={e.parent} className="prereq">
                      {e.parent}
                      <button
                        aria-label={'Remove ' + e.parent + ' dependency'}
                        className="plain"
                        onClick={() => cut(e.parent, e.child)}
                      >
                        <X />
                      </button>
                    </div>
                  ))}
                </div>
              </>
            ) : (
              <>
                <PanelTitle name="Run settings" />
                {hosted && (
                  <p>
                    Serverless · Up to 6 fixed tasks and 3 analyses. Groq receives fixture excerpts and
                    your analysis hypothesis. Use public data only. Keep the monitor open during
                    execution.
                  </p>
                )}
                <div className="fields">
                  <Field name="Inference provider">
                    <select
                      value={draft.provider_mode}
                      onChange={(e) =>
                        edit({ provider_mode: e.target.value as Draft['provider_mode'] })
                      }
                    >
                      {hosted ? (
                        <option value="groq">Groq · GPT-OSS 20B</option>
                      ) : (
                        <>
                          <option value="test">Deterministic test</option>
                          <option value="ollama">Ollama · local model</option>
                        </>
                      )}
                    </select>
                  </Field>
                  <Field name="On task failure">
                    <select
                      value={draft.failure_policy}
                      onChange={(e) =>
                        edit({ failure_policy: e.target.value as Draft['failure_policy'] })
                      }
                    >
                      <option value="fail_fast">Fail fast</option>
                      {!hosted && (
                        <option value="continue_independent">Continue independent tasks</option>
                      )}
                    </select>
                  </Field>
                  {(['concurrency', 'timeout_seconds', 'token_budget'] as const).map((key, i) => (
                    <Field
                      name={
                        hosted
                          ? ['Concurrency (1)', 'Workflow timeout (1–60 s)', 'Token budget (1–7,200)'][
                              i
                            ]
                          : [
                              'Concurrency (1–4)',
                              'Workflow timeout (1–600 s)',
                              'Token budget (1–16,384)',
                            ][i]
                      }
                      key={key}
                    >
                      <input
                        type="number"
                        value={limits[key]}
                        min={1}
                        max={hosted ? [1, 60, 7200][i] : [4, 600, 16384][i]}
                        onChange={(e) => edit({ limits: { ...limits, [key]: Number(e.target.value) } })}
                      />
                    </Field>
                  ))}
                  <p className="muted">
                    Select a task to edit its agent and dependencies. The template registers missing
                    agent roles in your workspace.
                  </p>
                  {g.nodes.length > 0 && (
                    <Field name="Select task">
                      <select value="" onChange={(e) => pick(e.target.value)}>
                        <option value="">Choose a task…</option>
                        {g.nodes.map((n) => (
                          <option key={n.key}>{n.key}</option>
                        ))}
                      </select>
                    </Field>
                  )}
                </div>
              </>
            )}
          </aside>
        </div>
      </fieldset>
      {!g.nodes.length ? (
        <Empty>Choose an agent role and add a task, or load the repository template.</Empty>
      ) : (
        <p className="hint">
          Connect the right port to a left port. Double-click an edge to remove it, or edit dependencies
          in Task settings. Layout is temporary.
        </p>
      )}
    </>
  )
}
