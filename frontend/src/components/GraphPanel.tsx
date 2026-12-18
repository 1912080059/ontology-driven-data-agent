import { useEffect, useMemo, useRef, useState } from 'react'
import cytoscape from 'cytoscape'
import { Clock3, Coins, Cpu, Layers, Maximize2, Network, RotateCcw, Wrench, X } from 'lucide-react'
import { ChatMessage, GraphData, RequestSummary } from '../types'
import { ExecutionPanel } from './ExecutionPanel'
import { formatDuration } from '../format'

interface Props {
  data: GraphData | null
  onClose: () => void
  requestSummary?: RequestSummary
  message?: ChatMessage
  active?: boolean
  onStop?: () => void
}

function propertySummary(data: GraphData | null): string {
  if (!data) return '等待图谱数据'
  return `${data.nodes.length} 节点 · ${data.edges.length} 条关系`
}

function formatPropertyValue(value: unknown): string {
  if (value === null || value === undefined || value === '') return '-'
  if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') return String(value)
  try {
    return JSON.stringify(value)
  } catch {
    return String(value)
  }
}

function normalizeProperties(properties: unknown): Array<[string, string]> {
  if (!properties) return []
  if (Array.isArray(properties)) return properties.flatMap((item) => normalizeProperties(item))
  if (typeof properties === 'object') {
    return Object.entries(properties as Record<string, unknown>)
      .filter(([key]) => key !== 'id' && key !== 'label')
      .map(([key, value]) => [key, formatPropertyValue(value)])
  }
  return [['属性', formatPropertyValue(properties)]]
}

/** 适配画布；单节点 / 小图时限制最大缩放，避免节点被放大到失真。 */
function fitGraph(cy: cytoscape.Core) {
  cy.fit(undefined, 40)
  if (cy.zoom() > 1.25) {
    cy.zoom(1.25)
    cy.center()
  }
}

export function GraphPanel({ data, onClose, requestSummary, message, active = false, onStop = () => {} }: Props) {
  const containerRef = useRef<HTMLDivElement>(null)
  const cyRef = useRef<cytoscape.Core | null>(null)
  const [selectedNode, setSelectedNode] = useState<string | null>(null)
  const [hoveredNode, setHoveredNode] = useState<{
    label: string
    properties: Array<[string, string]>
    x: number
    y: number
  } | null>(null)

  const elements = useMemo(() => {
    if (!data) return []
    return [
      ...data.nodes.map((node) => ({ data: { ...node } })),
      ...data.edges.map((edge) => ({ data: { ...edge } })),
    ]
  }, [data])

  useEffect(() => {
    if (!containerRef.current || !data || elements.length === 0) return

    const cy = cytoscape({
      container: containerRef.current,
      elements,
      minZoom: 0.25,
      maxZoom: 2.5,
      wheelSensitivity: 0.2,
      style: [
        {
          selector: 'node',
          style: {
            'background-color': '#ffffff',
            'border-width': 2.5,
            'border-color': '#6fc3b7',
            color: '#13201a',
            label: 'data(label)',
            'font-family': 'PingFang SC, Microsoft YaHei, sans-serif',
            'font-size': 12,
            'font-weight': 700,
            'text-valign': 'bottom',
            'text-halign': 'center',
            'text-margin-y': 6,
            'text-background-color': '#ffffff',
            'text-background-opacity': 0.94,
            'text-background-padding': '3px',
            'text-background-shape': 'roundrectangle',
            height: 40,
            width: 40,
          },
        },
        {
          selector: 'edge',
          style: {
            width: 1.5,
            'line-color': '#b3c3b2',
            'target-arrow-color': '#b3c3b2',
            'target-arrow-shape': 'triangle',
            'curve-style': 'bezier',
            label: 'data(label)',
            color: '#5d6a61',
            'font-family': 'PingFang SC, Microsoft YaHei, sans-serif',
            'font-size': 9,
            'text-wrap': 'wrap',
            'text-max-width': '96px',
            'text-background-color': '#ffffff',
            'text-background-opacity': 0.92,
            'text-background-padding': '2px',
          },
        },
        {
          selector: '.faded',
          style: { opacity: 0.14, 'text-opacity': 0.06 },
        },
        {
          selector: '.highlighted',
          style: {
            opacity: 1,
            'background-color': '#e1f3ee',
            'border-color': '#0f766e',
            'border-width': 3,
            'line-color': '#0f766e',
            'target-arrow-color': '#0f766e',
            'z-index': 10,
          },
        },
      ],
      layout: data.nodes.length <= 1
        ? { name: 'circle', padding: 40, animate: false }
        : {
            name: 'cose',
            animate: false,
            padding: 36,
            randomize: false,
            componentSpacing: 60,
            nodeOverlap: 8,
            idealEdgeLength: () => 84,
            edgeElasticity: () => 80,
            nestingFactor: 1.2,
            gravity: 0.6,
            numIter: 600,
            initialTemp: 160,
            coolingFactor: 0.95,
            minTemp: 1.0,
          },
    })

    cyRef.current = cy

    const clearHighlight = () => {
      cy.elements().removeClass('faded highlighted')
      setSelectedNode(null)
    }

    const updateHoverCard = (event: cytoscape.EventObject) => {
      const node = event.target
      const renderedPosition = node.renderedPosition()
      setHoveredNode({
        label: String(node.data('label') ?? node.id()),
        properties: normalizeProperties(node.data('properties')),
        x: renderedPosition.x,
        y: renderedPosition.y,
      })
    }

    cy.on('tap', (event) => {
      if (event.target === cy) clearHighlight()
    })
    cy.on('tap', 'node', (event) => {
      const node = event.target
      const neighborhood = node.closedNeighborhood()
      cy.elements().addClass('faded').removeClass('highlighted')
      neighborhood.removeClass('faded').addClass('highlighted')
      node.addClass('highlighted')
      setSelectedNode(String(node.data('label') ?? node.id()))
    })
    cy.on('mouseover', 'node', updateHoverCard)
    cy.on('mousemove', 'node', updateHoverCard)
    cy.on('mouseout', 'node', () => setHoveredNode(null))
    cy.on('pan zoom resize', () => setHoveredNode(null))
    cy.ready(() => fitGraph(cy))

    return () => {
      cy.destroy()
      cyRef.current = null
    }
  }, [data, elements])

  const resetView = () => {
    const cy = cyRef.current
    if (!cy) return
    cy.elements().removeClass('faded highlighted')
    fitGraph(cy)
    setSelectedNode(null)
    setHoveredNode(null)
  }

  const timeline = requestSummary?.timeline ?? []
  const metrics = [
    { label: '总耗时', value: formatDuration(requestSummary?.total_duration_ms), icon: Clock3, tone: 'text-[var(--app-green)] bg-[var(--app-green-soft)]' },
    { label: 'LLM', value: formatDuration(requestSummary?.llm_ms), icon: Cpu, tone: 'text-[var(--app-blue)] bg-[var(--app-blue-soft)]' },
    { label: '工具', value: formatDuration(requestSummary?.tools_ms), icon: Wrench, tone: 'text-[var(--app-amber)] bg-[var(--app-amber-soft)]' },
    { label: 'Token', value: requestSummary?.total_tokens?.toLocaleString() ?? '0', icon: Layers, tone: 'text-[#6b4fa0] bg-[#efe9f8]' },
  ]

  return (
    <aside className="grid h-full min-h-0 grid-rows-[72px_minmax(220px,32%)_minmax(0,1fr)] bg-[#f7faf7]">
      <header className="flex items-center justify-between gap-3 border-b border-[var(--app-line)] px-4">
        <div className="min-w-0">
          <div className="flex items-center gap-2 text-sm font-bold text-[var(--app-text)]">
            <span className="grid h-6 w-6 place-items-center rounded-lg bg-[var(--app-green-soft)] text-[#0f766e]">
              <Network className="h-3.5 w-3.5" aria-hidden="true" />
            </span>
            图谱与 Trace
          </div>
          <div className="mt-1 truncate pl-8 text-[11px] font-medium text-[var(--app-muted)]">{propertySummary(data)}</div>
        </div>
        <div className="flex items-center gap-1">
          <button type="button" onClick={resetView} className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-transparent text-[var(--app-muted)] transition-colors hover:border-[var(--app-line)] hover:bg-white hover:text-[var(--app-text)]" title="重置视图">
            <RotateCcw className="h-3.5 w-3.5" />
          </button>
          <button type="button" onClick={() => { const cy = cyRef.current; if (cy) fitGraph(cy) }} className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-transparent text-[var(--app-muted)] transition-colors hover:border-[var(--app-line)] hover:bg-white hover:text-[var(--app-text)]" title="适配画布">
            <Maximize2 className="h-3.5 w-3.5" />
          </button>
          <button type="button" onClick={onClose} className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-transparent text-[var(--app-muted)] transition-colors hover:border-[var(--app-line)] hover:bg-white hover:text-[var(--app-text)]" title="关闭面板">
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      </header>

      <section className="relative min-h-0 overflow-hidden border-b border-[var(--app-line)] bg-white">
        <div className="dot-grid absolute inset-0 opacity-70" aria-hidden="true" />
        {data && data.nodes.length > 0 ? (
          <>
            <div ref={containerRef} className="relative h-full w-full" />
            {selectedNode && (
              <div className="absolute left-3 top-3 z-20 rounded-lg border border-[#bfe2db] bg-[var(--app-green-soft)] px-2.5 py-1 text-[11px] font-semibold text-[#0f766e] shadow-sm">
                已选中：{selectedNode}
              </div>
            )}
            <div className="pointer-events-none absolute bottom-2.5 left-1/2 z-20 -translate-x-1/2 whitespace-nowrap rounded-full bg-white/90 px-2.5 py-1 text-[10px] text-[var(--app-subtle)] shadow-sm ring-1 ring-[var(--app-line)]">
              点击节点高亮邻接关系 · 滚轮缩放 · 拖拽平移
            </div>
            {hoveredNode && (
              <div
                className="pointer-events-none absolute z-30 max-w-xs rounded-xl border border-[var(--app-line)] bg-white px-3 py-2 text-xs text-[var(--app-muted)] shadow-xl"
                style={{
                  left: Math.min(hoveredNode.x + 14, Math.max(12, (containerRef.current?.clientWidth ?? 320) - 260)),
                  top: Math.max(12, hoveredNode.y - 12),
                }}
              >
                <div className="mb-1 border-b border-[var(--app-line)] pb-1 font-semibold text-[var(--app-text)]">{hoveredNode.label}</div>
                {hoveredNode.properties.length > 0 ? (
                  <div className="space-y-1">
                    {hoveredNode.properties.slice(0, 8).map(([key, value]) => (
                      <div key={`${key}:${value}`} className="grid grid-cols-[88px_minmax(0,1fr)] gap-2">
                        <span className="truncate text-[var(--app-subtle)]">{key}</span>
                        <span className="break-words text-[var(--app-muted)]">{value}</span>
                      </div>
                    ))}
                    {hoveredNode.properties.length > 8 && <div className="pt-1 text-[var(--app-subtle)]">还有 {hoveredNode.properties.length - 8} 项属性</div>}
                  </div>
                ) : (
                  <div className="text-[var(--app-subtle)]">暂无属性</div>
                )}
              </div>
            )}
          </>
        ) : (
          <div className="relative flex h-full flex-col items-center justify-center gap-2 px-6 text-center">
            <span className="grid h-11 w-11 place-items-center rounded-2xl bg-[var(--app-soft)] text-[var(--app-subtle)] ring-1 ring-[var(--app-line)]">
              <Network className="h-5 w-5" aria-hidden="true" />
            </span>
            <div className="text-[13px] font-semibold text-[var(--app-muted)]">暂无图谱数据</div>
            <p className="text-xs text-[var(--app-subtle)]">查询产生实体路径后，这里会显示对象与关系上下文</p>
          </div>
        )}
      </section>

      <section className="min-h-0 overflow-y-auto p-3 scrollbar-thin">
        <ExecutionPanel message={message} active={active} onStop={onStop} />
        <div className="mb-3 grid grid-cols-2 gap-2">
          {metrics.map((metric) => {
            const Icon = metric.icon
            return (
              <div key={metric.label} className="rounded-xl border border-[var(--app-line)] bg-white p-2.5">
                <div className="flex items-center gap-1.5 text-[11px] text-[var(--app-subtle)]">
                  <span className={`grid h-5 w-5 place-items-center rounded-md ${metric.tone}`}>
                    <Icon className="h-3 w-3" aria-hidden="true" />
                  </span>
                  {metric.label}
                </div>
                <div className="mt-1.5 truncate text-lg font-extrabold tabular-nums text-[var(--app-text)]">{metric.value}</div>
              </div>
            )
          })}
          <div className="col-span-2 rounded-xl border border-[var(--app-line)] bg-gradient-to-br from-white to-[#f3f9f6] p-3">
            <div className="flex items-center gap-1.5 text-[11px] text-[var(--app-subtle)]">
              <span className="grid h-5 w-5 place-items-center rounded-md bg-[var(--app-green-soft)] text-[var(--app-green)]">
                <Coins className="h-3 w-3" aria-hidden="true" />
              </span>
              本次请求费用
            </div>
            <div className="mt-1.5 truncate text-xl font-extrabold tabular-nums text-[var(--app-text)]">¥{(requestSummary?.estimated_cost_usd ?? 0).toFixed(4)}</div>
          </div>
        </div>

        <div className="overflow-hidden rounded-xl border border-[var(--app-line)] bg-white">
          {timeline.length > 0 ? timeline.slice(0, 8).map((item, index) => (
            <div key={`${item.event}-${item.offset_ms}-${index}`} className="grid min-h-[42px] grid-cols-[58px_minmax(0,1fr)_auto] items-center gap-2 border-b border-[var(--app-line)] px-3 text-xs last:border-b-0">
              <time className="tabular-nums text-[var(--app-subtle)]">+{formatDuration(item.offset_ms)}</time>
              <strong className="truncate font-semibold text-[var(--app-text)]">{item.tool ?? item.event}</strong>
              <span className="whitespace-nowrap tabular-nums text-[var(--app-subtle)]">{item.duration_ms != null ? formatDuration(item.duration_ms) : requestSummary?.status ?? 'ready'}</span>
            </div>
          )) : (
            <div className="px-3 py-5 text-center text-xs text-[var(--app-subtle)]">Trace summary 将在请求完成后显示</div>
          )}
        </div>
      </section>
    </aside>
  )
}