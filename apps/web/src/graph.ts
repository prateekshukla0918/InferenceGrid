import { hosted } from './hosted.ts'
import type { Agent, Draft, Graph, Edge, Role, Spec } from './types.ts'

export const roles: Record<Role, { name: string; skill: string }> = {
  planner: { name: 'Planner', skill: 'workflow.plan' },
  analysis: { name: 'Analyst', skill: 'analysis.text' },
  verifier: { name: 'Verifier', skill: 'evidence.verify' },
  synthesis: { name: 'Synthesizer', skill: 'report.compose' },
}
export const topics = ['architecture', 'dependencies', 'performance']
export function role(skill: string): Role {
  return skill === 'workflow.plan'
    ? 'planner'
    : skill === 'evidence.verify'
      ? 'verifier'
      : skill === 'report.compose'
        ? 'synthesis'
        : 'analysis'
}
export function usable(agent: Agent) {
  return (
    agent.current &&
    agent.enabled &&
    agent.config.available &&
    agent.config.scope === 'fixture' &&
    (!['analysis', 'verifier'].includes(agent.role) || agent.tool_grants.includes('fixture.read'))
  )
}
export function registration(r: Role) {
  return {
    name: 'Review ' + roles[r].name,
    role: r,
    capabilities: [roles[r].skill, ...(r === 'analysis' ? ['repository.inventory'] : [])].map(
      (capability) => ({ capability }),
    ),
    tool_grants: ['analysis', 'verifier'].includes(r) ? ['fixture.read'] : [],
  }
}
export const blank = (): Draft => ({
  name: 'Untitled workflow',
  graph: { nodes: [], edges: [] },
  limits: hosted
    ? { timeout_seconds: 60, concurrency: 1, token_budget: 7200 }
    : { timeout_seconds: 600, concurrency: 3, token_budget: 16384 },
  failure_policy: 'fail_fast',
  provider_mode: hosted ? 'groq' : 'test',
})
export function spec(agent: Agent, key: string, topic = 'architecture'): Spec {
  const r = agent.role
  return {
    key,
    agent_id: agent.id,
    capability: roles[r].skill,
    priority: 50,
    timeout_seconds: 120,
    input:
      r === 'planner'
        ? { question: 'Review the fixture declarations and performance hypothesis.' }
        : r === 'analysis'
          ? { topic }
          : {},
  }
}
export function review(agents: Record<Role, Agent>): Graph {
  return {
    nodes: [
      spec(agents.planner, 'plan'),
      ...topics.map((t) => spec(agents.analysis, t, t)),
      spec(agents.verifier, 'verify'),
      spec(agents.synthesis, 'report'),
    ],
    edges: [
      ...topics.flatMap((t) => [
        { parent: 'plan', child: t },
        { parent: t, child: 'verify' },
      ]),
      { parent: 'verify', child: 'report' },
    ],
  }
}
export function remove(graph: Graph, key: string): Graph {
  return {
    nodes: graph.nodes.filter((n) => n.key !== key),
    edges: graph.edges.filter((e) => e.parent !== key && e.child !== key),
  }
}
export function rename(g: Graph, key: string, next: string): Graph {
  if (!/^[a-z][a-z0-9_]{0,63}$/.test(next) || g.nodes.some((n) => n.key === next && n.key !== key))
    throw new Error(
      'Use a unique task key of up to 64 lowercase letters, digits and underscores. Start with a letter.',
    )
  return {
    nodes: g.nodes.map((n) => (n.key === key ? { ...n, key: next } : n)),
    edges: g.edges.map((e) => ({
      parent: e.parent === key ? next : e.parent,
      child: e.child === key ? next : e.child,
    })),
  }
}
// Longest parent path sets the column. Keep blocked drafts visible for repair.
export function layout(ids: string[], edges: Edge[]) {
  const left = new Set(ids),
    depth = new Map<string, number>()
  let changed = true
  while (changed && left.size) {
    changed = false
    for (const id of left) {
      const parents = edges.filter((e) => e.child === id).map((e) => e.parent)
      if (parents.every((k) => depth.has(k))) {
        depth.set(id, Math.max(0, ...parents.map((k) => 1 + depth.get(k)!)))
        left.delete(id)
        changed = true
      }
    }
  }
  const cols = new Map<number, string[]>()
  for (const id of ids) {
    const col = depth.get(id) ?? 0
    cols.set(col, [...(cols.get(col) || []), id])
  }
  const positions: Record<string, { x: number; y: number }> = {}
  cols.forEach((items, col) =>
    items.forEach((id, i) => {
      positions[id] = { x: col * 246, y: (i - (items.length - 1) / 2) * 138 }
    }),
  )
  return { positions, blocked: [...left] }
}
export function connect(g: Graph, parent: string, child: string): Graph {
  if (![parent, child].every((key) => g.nodes.some((n) => n.key === key)))
    throw new Error('Both tasks must exist before connecting them.')
  if (parent === child) throw new Error('A task cannot depend on itself.')
  if (g.edges.some((e) => e.child === child && e.parent === parent))
    throw new Error('This dependency already exists.')
  const edges = [...g.edges, { parent, child }]
  if (
    layout(
      g.nodes.map((n) => n.key),
      edges,
    ).blocked.length
  )
    throw new Error('This dependency would create a cycle. Connect a task to a later step.')
  return { ...g, edges }
}
export function check(d: Draft) {
  if (!d.name.trim()) throw new Error('Enter a workflow name.')
  if (!d.graph.nodes.length) throw new Error('Add at least one task.')
  const blocked = layout(
    d.graph.nodes.map((n) => n.key),
    d.graph.edges,
  ).blocked
  if (blocked.length) throw new Error('Cycle or missing dependency blocks ' + blocked.join(', ') + '.')
  if (d.graph.nodes.filter((n) => role(n.capability) === 'planner').length > 1)
    throw new Error('Only one planner is supported per workflow.')
  for (const n of d.graph.nodes) {
    const parents = d.graph.edges
      .filter((e) => e.child === n.key)
      .map((e) => d.graph.nodes.find((x) => x.key === e.parent)!)
    const r = role(n.capability)
    if (r === 'planner' && (!n.input.question?.trim() || parents.length))
      throw new Error(n.key + ' needs a question and cannot have dependencies.')
    if (
      r === 'verifier' &&
      !parents.some((p) => role(p.capability) === 'analysis' || p.input.expand?.length)
    )
      throw new Error(n.key + ' needs an analysis task as a dependency.')
    if (r === 'synthesis' && parents.filter((p) => role(p.capability) === 'verifier').length !== 1)
      throw new Error(n.key + ' needs exactly one verifier as a dependency.')
  }
}
