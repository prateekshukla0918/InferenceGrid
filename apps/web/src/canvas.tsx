import { useState } from 'react'
import {
  Background,
  Controls,
  Handle,
  Position,
  ReactFlow,
  MarkerType,
  type Node,
  type NodeProps,
} from '@xyflow/react'
import { Bot, FileText, GitFork, ShieldCheck, Layers3, Maximize2, Minimize2 } from 'lucide-react'
import type { Edge, Role } from './types'
import { layout, role, roles } from './graph'
import { Status, title } from './ui'

export type Tile = { key: string; name?: string; capability: string; state?: string; note?: string }
const icons = { planner: GitFork, analysis: Bot, verifier: ShieldCheck, synthesis: FileText }
export function RoleIcon({ kind }: { kind: Role }) {
  const Icon = icons[kind]
  return (
    <span className={'tile ' + kind}>
      <Icon size={19} />
    </span>
  )
}
function Step({ data, selected, isConnectable }: NodeProps<Node<Tile>>) {
  const kind = role(data.capability)
  return (
    <div
      className={'step ' + (selected ? 'selected ' : '') + (data.state || '')}
      data-key={data.name || data.key}
    >
      <Handle position={Position.Left} type="target" isConnectable={isConnectable} />
      <div className="step-main">
        <RoleIcon kind={kind} />
        <div className="min-w-0">
          <strong title={data.name || data.key}>{title(data.name || data.key)}</strong>
          <small>{roles[kind].name}</small>
        </div>
      </div>
      <div className="step-foot">
        {data.state ? <Status state={data.state} /> : <span className="mono">{data.capability}</span>}
        <span>{data.note}</span>
      </div>
      <Handle position={Position.Right} type="source" isConnectable={isConnectable} />
    </div>
  )
}
const types = { step: Step }
type Props = {
  items: Tile[]
  edges: Edge[]
  selected: string
  pick: (id: string) => void
  add?: (a: string, b: string) => void
  cut?: (edge: Edge) => void
}
export function Canvas({ items, edges, selected, pick, add, cut }: Props) {
  const [moves, move] = useState<Record<string, { x: number; y: number }>>({})
  const [full, expand] = useState(false)
  const [reset, bump] = useState(0)
  const { positions } = layout(
    items.map((n) => n.key),
    edges,
  )
  const nodes: Node<Tile>[] = items.map((n) => ({
    id: n.key,
    type: 'step',
    measured: { width: 183, height: 105 },
    position: Object.hasOwn(moves, n.key) ? moves[n.key] : positions[n.key],
    data: n,
    selected: n.key === selected,
    ariaLabel: title(n.name || n.key) + ' task',
  }))
  const lines = edges.map(({ parent, child }, i) => {
    const source = items.find((n) => n.key === parent)
    const selectedPath = selected === parent || selected === child
    const color = source?.state === 'SUCCEEDED' ? '#4bbbb0' : selectedPath ? '#ab99f4' : '#525c70'
    return {
      id: String(i),
      source: parent,
      target: child,
      style: { stroke: color, strokeWidth: selectedPath ? 2 : 1.6 },
      animated: source?.state === 'RUNNING',
      markerEnd: { type: MarkerType.ArrowClosed, color, width: 14, height: 14 },
    }
  })
  return (
    <section
      className={'panel canvas ' + (full ? 'full' : '')}
      onKeyDown={(e) => {
        if (e.key === 'Escape') expand(false)
      }}
    >
      <div className="canvas-head">
        <h2>
          <Layers3 size={16} />
          {add ? 'Workflow canvas' : 'Execution graph'}
        </h2>
        <span className="muted">
          {items.length} {items.length === 1 ? 'task' : 'tasks'} · {edges.length}{' '}
          {edges.length === 1 ? 'edge' : 'edges'}
        </span>
        <div className="ml-auto flex items-center gap-3">
          <button
            className="plain"
            onClick={() => {
              move({})
              bump(reset + 1)
            }}
          >
            Auto layout
          </button>
          <button
            className="plain"
            title={full ? 'Exit fullscreen' : 'Fullscreen'}
            aria-label={full ? 'Exit fullscreen' : 'Fullscreen'}
            onClick={() => expand(!full)}
          >
            {full ? <Minimize2 /> : <Maximize2 />}
          </button>
        </div>
      </div>
      <div className="flow-body">
        <ReactFlow
          key={reset + '-' + items.map((i) => i.key).join(':') + '-' + edges.length + '-' + full}
          nodes={nodes}
          edges={lines}
          nodeTypes={types}
          colorMode="dark"
          fitView
          fitViewOptions={{ padding: 0.1, minZoom: 0.68, maxZoom: 1.12 }}
          minZoom={0.15}
          maxZoom={1.8}
          nodesConnectable={Boolean(add)}
          onConnect={({ source, target }) => add?.(source, target)}
          onNodeClick={(_, node) => pick(node.id)}
          onNodesChange={(changes) => {
            for (const c of changes) {
              if (c.type === 'position' && c.position)
                move((prev) => ({ ...prev, [c.id]: c.position! }))
              if (c.type === 'select' && c.selected) pick(c.id)
            }
          }}
          onEdgeDoubleClick={(_, edge) => cut?.(edges[Number(edge.id)])}
          deleteKeyCode={null}
          nodesDraggable={true}
          zoomOnDoubleClick={false}
        >
          <Background gap={19} size={1.05} color="#353c49" />
          <Controls showInteractive={false} />
        </ReactFlow>
        {!items.length && (
          <div className="canvas-empty">Add a task or load the repository template</div>
        )}
      </div>
    </section>
  )
}
