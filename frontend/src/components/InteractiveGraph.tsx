import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { Maximize2, Minus, Network, Plus, RotateCcw } from 'lucide-react'
import type { GraphEdgeItem, GraphNodeItem, Lang, PredictedHiddenLink } from '../types'

interface Props {
  lang: Lang
  nodes: GraphNodeItem[]
  edges: GraphEdgeItem[]
  selectedNodeId: string | null
  highlightedNodeIds?: string[]
  highlightedEdgeKeys?: string[]
  predictedLinks?: PredictedHiddenLink[]
  showPredictions?: boolean
  communityMap?: Record<string, number>
  colorByCommunity?: boolean
  selectedEdgeId?: string | null
  onSelectEdge?: (edgeId: string | null) => void
  selectedPredictionKey?: string | null
  onSelectPrediction?: (pred: PredictedHiddenLink | null) => void
  maxNodes?: number
  heightClass?: string
  onSelectNode: (nodeId: string | null) => void
  onOpenFullModal?: () => void
}

interface Pt {
  x: number
  y: number
}

const COMMUNITY_COLORS = [
  { fill: '#4F46E5', ring: 'rgba(79, 70, 229, 0.16)' },
  { fill: '#059669', ring: 'rgba(5, 150, 105, 0.16)' },
  { fill: '#D97706', ring: 'rgba(217, 119, 6, 0.16)' },
  { fill: '#7C3AED', ring: 'rgba(124, 58, 237, 0.16)' },
  { fill: '#E11D48', ring: 'rgba(225, 29, 72, 0.16)' },
  { fill: '#0284C7', ring: 'rgba(2, 132, 199, 0.16)' },
]

function nodeAccent(
  node: GraphNodeItem,
  colorByCommunity?: boolean,
  communityMap?: Record<string, number>,
): { fill: string; ring: string } {
  if (colorByCommunity && communityMap && node.id in communityMap) {
    const cIdx = Math.abs(communityMap[node.id]) % COMMUNITY_COLORS.length
    return COMMUNITY_COLORS[cIdx]
  }
  switch (node.type) {
    case 'Person':
      return { fill: 'var(--color-primary)', ring: 'var(--tint-primary-bg)' }
    case 'Org':
      return { fill: 'var(--tint-info-fg)', ring: 'var(--tint-info-bg)' }
    case 'Event':
      return { fill: 'var(--tint-warn-fg)', ring: 'var(--tint-warn-bg)' }
    case 'Location':
      return { fill: 'var(--tint-success-fg)', ring: 'var(--tint-success-bg)' }
    case 'TechnicalArtifact':
      return { fill: 'var(--tint-purple-fg)', ring: 'var(--tint-purple-bg)' }
    default:
      return { fill: 'var(--color-muted)', ring: 'var(--color-surface-strong)' }
  }
}

function shortEdgeRel(rel: string): string {
  const s = rel.replace(/_/g, ' ').toLowerCase()
  return s.length > 22 ? `${s.slice(0, 20)}…` : s
}

export function InteractiveGraph({
  lang,
  nodes,
  edges,
  selectedNodeId,
  highlightedNodeIds,
  highlightedEdgeKeys,
  predictedLinks = [],
  showPredictions = false,
  communityMap,
  colorByCommunity = false,
  selectedEdgeId = null,
  onSelectEdge,
  selectedPredictionKey = null,
  onSelectPrediction,
  maxNodes = 26,
  heightClass = 'h-[285px]',
  onSelectNode,
  onOpenFullModal,
}: Props) {
  const uid = useId().replace(/:/g, '')
  const gridId = `dupin-grid-${uid}`
  const shadowId = `dupin-shadow-${uid}`

  const hlNodeSet = useMemo(() => new Set(highlightedNodeIds || []), [highlightedNodeIds])
  const hlEdgeSet = useMemo(() => new Set(highlightedEdgeKeys || []), [highlightedEdgeKeys])
  const hasHighlight = hlNodeSet.size > 0
  const vi = lang === 'vi'
  const svgRef = useRef<SVGSVGElement | null>(null)

  const [hoveredNodeId, setHoveredNodeId] = useState<string | null>(null)
  const [hoveredPredKey, setHoveredPredKey] = useState<string | null>(null)
  const [zoom, setZoom] = useState(1)
  const [pan, setPan] = useState<Pt>({ x: 0, y: 0 })
  const [draggedPos, setDraggedPos] = useState<Record<string, Pt>>({})

  const dragStateRef = useRef<{
    mode: 'node' | 'pan' | null
    nodeId?: string
    startClient: Pt
    startVal: Pt
    moved: boolean
  }>({ mode: null, startClient: { x: 0, y: 0 }, startVal: { x: 0, y: 0 }, moved: false })

  // Deterministic force-directed layout retaining pinned/highlighted/selected endpoints
  const sim = useMemo(() => {
    const deg = new Map<string, number>()
    for (const n of nodes) deg.set(n.id, 0)
    for (const e of edges) {
      deg.set(e.source_id, (deg.get(e.source_id) || 0) + 1)
      deg.set(e.target_id, (deg.get(e.target_id) || 0) + 1)
    }

    const pinned = new Set<string>(hlNodeSet)
    if (selectedNodeId) pinned.add(selectedNodeId)
    if (selectedEdgeId) {
      const se = edges.find((e) => e.id === selectedEdgeId)
      if (se) {
        pinned.add(se.source_id)
        pinned.add(se.target_id)
      }
    }
    if (selectedPredictionKey) {
      const sp = predictedLinks.find((p) => p.pair_key === selectedPredictionKey)
      if (sp) {
        pinned.add(sp.source_id)
        pinned.add(sp.target_id)
      }
    }

    const sorted = nodes.slice().sort((a, b) => {
      const aPin = pinned.has(a.id) ? 1 : 0
      const bPin = pinned.has(b.id) ? 1 : 0
      if (aPin !== bPin) return bPin - aPin
      return (deg.get(b.id) || 0) - (deg.get(a.id) || 0)
    })

    const topNodes = sorted.slice(0, Math.max(maxNodes, Math.min(sorted.length, pinned.size)))
    const idSet = new Set(topNodes.map((n) => n.id))
    const visibleEdges = edges.filter((e) => idSet.has(e.source_id) && idSet.has(e.target_id))
    const visiblePredictions = showPredictions
      ? predictedLinks.filter((p) => idSet.has(p.source_id) && idSet.has(p.target_id))
      : []

    const isWide = maxNodes > 40
    const W = isWide ? 880 : 540
    const H = isWide ? 540 : 315
    const cx = W / 2
    const cy = H / 2
    const pos = new Map<string, Pt>()

    if (topNodes.length === 0) return { topNodes, visibleEdges, visiblePredictions, pos, deg, W, H }

    // Concentric seed weighted by degree
    pos.set(topNodes[0].id, { x: cx, y: cy })
    topNodes.slice(1).forEach((n, idx) => {
      const ringSize = Math.max(1, topNodes.length - 1)
      const angle = (2 * Math.PI * idx) / ringSize - Math.PI / 2
      const rxBase = isWide ? 290 : 165
      const ryBase = isWide ? 185 : 108
      const rx = idx % 2 === 0 ? rxBase : rxBase * 0.68
      const ry = idx % 2 === 0 ? ryBase : ryBase * 0.68
      pos.set(n.id, { x: cx + rx * Math.cos(angle), y: cy + ry * Math.sin(angle) })
    })

    const vel = new Map<string, Pt>()
    for (const n of topNodes) vel.set(n.id, { x: 0, y: 0 })

    const springLen = isWide ? 120 : 98
    const repulsionConst = isWide ? 3600 : 2700

    for (let iter = 0; iter < 65; iter++) {
      const force = new Map<string, Pt>()
      for (const n of topNodes) force.set(n.id, { x: 0, y: 0 })

      for (let i = 0; i < topNodes.length; i++) {
        for (let j = i + 1; j < topNodes.length; j++) {
          const u = topNodes[i].id
          const v = topNodes[j].id
          const pu = pos.get(u)!
          const pv = pos.get(v)!
          let dx = pu.x - pv.x
          let dy = pu.y - pv.y
          const d2 = Math.max(140, dx * dx + dy * dy)
          const d = Math.sqrt(d2)
          const rep = repulsionConst / d2
          dx /= d
          dy /= d
          force.get(u)!.x += dx * rep
          force.get(u)!.y += dy * rep
          force.get(v)!.x -= dx * rep
          force.get(v)!.y -= dy * rep
        }
      }

      for (const e of visibleEdges) {
        const pu = pos.get(e.source_id)!
        const pv = pos.get(e.target_id)!
        const dx = pv.x - pu.x
        const dy = pv.y - pu.y
        const d = Math.max(1, Math.sqrt(dx * dx + dy * dy))
        const pull = (d - springLen) * 0.032
        const fx = (dx / d) * pull
        const fy = (dy / d) * pull
        force.get(e.source_id)!.x += fx
        force.get(e.source_id)!.y += fy
        force.get(e.target_id)!.x -= fx
        force.get(e.target_id)!.y -= fy
      }

      for (let i = 0; i < topNodes.length; i++) {
        const id = topNodes[i].id
        const p = pos.get(id)!
        const f = force.get(id)!
        f.x += (cx - p.x) * (i === 0 ? 0.18 : 0.025)
        f.y += (cy - p.y) * (i === 0 ? 0.18 : 0.025)
        const v = vel.get(id)!
        v.x = (v.x + f.x) * 0.65
        v.y = (v.y + f.y) * 0.65
        p.x = Math.max(46, Math.min(W - 46, p.x + v.x))
        p.y = Math.max(30, Math.min(H - 30, p.y + v.y))
      }
    }

    return { topNodes, visibleEdges, visiblePredictions, pos, deg, W, H }
  }, [nodes, edges, maxNodes, hlNodeSet, selectedNodeId, selectedEdgeId, selectedPredictionKey, predictedLinks, showPredictions])

  const selectedEdgeObj = useMemo(
    () => (selectedEdgeId ? sim.visibleEdges.find((e) => e.id === selectedEdgeId) || null : null),
    [selectedEdgeId, sim.visibleEdges],
  )
  const selectedPredObj = useMemo(
    () => (selectedPredictionKey ? sim.visiblePredictions.find((p) => p.pair_key === selectedPredictionKey) || null : null),
    [selectedPredictionKey, sim.visiblePredictions],
  )

  const focusNodeId = hoveredNodeId || selectedNodeId
  const connectedSet = useMemo(() => {
    const s = new Set<string>()
    if (selectedEdgeObj) {
      s.add(selectedEdgeObj.source_id)
      s.add(selectedEdgeObj.target_id)
    }
    if (selectedPredObj) {
      s.add(selectedPredObj.source_id)
      s.add(selectedPredObj.target_id)
    }
    if (!focusNodeId) return s
    s.add(focusNodeId)
    for (const e of sim.visibleEdges) {
      if (e.source_id === focusNodeId) s.add(e.target_id)
      else if (e.target_id === focusNodeId) s.add(e.source_id)
    }
    return s
  }, [focusNodeId, selectedEdgeObj, selectedPredObj, sim.visibleEdges])

  function getPos(id: string): Pt {
    return draggedPos[id] || sim.pos.get(id) || { x: sim.W / 2, y: sim.H / 2 }
  }

  function clientToSvgDelta(dxPx: number, dyPx: number): Pt {
    const el = svgRef.current
    if (!el) return { x: dxPx, y: dyPx }
    const rect = el.getBoundingClientRect()
    if (!rect.width || !rect.height) return { x: dxPx, y: dyPx }
    return {
      x: (dxPx * (sim.W / rect.width)) / zoom,
      y: (dyPx * (sim.H / rect.height)) / zoom,
    }
  }

  function handlePointerMove(e: React.PointerEvent<SVGSVGElement>) {
    const st = dragStateRef.current
    if (!st.mode) return
    const dxPx = e.clientX - st.startClient.x
    const dyPx = e.clientY - st.startClient.y
    if (Math.hypot(dxPx, dyPx) > 3) st.moved = true
    if (st.mode === 'node' && st.nodeId) {
      const d = clientToSvgDelta(dxPx, dyPx)
      setDraggedPos((prev) => ({
        ...prev,
        [st.nodeId!]: { x: st.startVal.x + d.x, y: st.startVal.y + d.y },
      }))
    } else if (st.mode === 'pan') {
      const el = svgRef.current
      const rect = el?.getBoundingClientRect()
      const sx = rect?.width ? sim.W / rect.width : 1
      const sy = rect?.height ? sim.H / rect.height : 1
      setPan({ x: st.startVal.x + dxPx * sx, y: st.startVal.y + dyPx * sy })
    }
  }

  function handlePointerUp() {
    const st = dragStateRef.current
    if (st.mode === 'node' && st.nodeId && !st.moved) {
      onSelectNode(selectedNodeId === st.nodeId ? null : st.nodeId)
    }
    dragStateRef.current.mode = null
  }

  useEffect(() => {
    const el = svgRef.current
    if (!el) return
    const onNativeWheel = (e: WheelEvent) => {
      e.preventDefault()
      const delta = e.deltaY < 0 ? 0.12 : -0.12
      setZoom((z) => Math.max(0.55, Math.min(2.5, Number((z + delta).toFixed(2)))))
    }
    el.addEventListener('wheel', onNativeWheel, { passive: false })
    return () => el.removeEventListener('wheel', onNativeWheel)
  }, [sim.topNodes.length])

  const hasFocus = Boolean(focusNodeId || selectedEdgeObj || selectedPredObj)

  const fillHeight = heightClass.includes('h-full')

  return (
    <div
      className={`relative flex flex-col ${fillHeight ? 'h-full min-h-0 flex-1 overflow-hidden border rounded-lg' : 'border-b'}`}
      style={{
        borderColor: 'var(--color-hairline)',
        background: 'radial-gradient(85% 95% at 50% 45%, var(--tint-info-bg) 0%, transparent 70%), var(--color-surface-card)',
      }}
    >
      {sim.topNodes.length === 0 ? (
        <div className={`flex ${heightClass} flex-col items-center justify-center text-center text-[12px]`} style={{ color: 'var(--color-muted)' }}>
          <Network className="mb-2 h-6 w-6 opacity-45" />
          <span>{vi ? 'Chưa có thực thể trong mạng liên kết' : 'No entities in graph yet'}</span>
        </div>
      ) : (
        <>
          <div className="relative min-h-0 flex-1">
            <svg
              ref={svgRef}
              viewBox={`0 0 ${sim.W} ${sim.H}`}
              onPointerDown={(e) => {
                if (e.target === e.currentTarget) {
                  dragStateRef.current = {
                    mode: 'pan',
                    startClient: { x: e.clientX, y: e.clientY },
                    startVal: { ...pan },
                    moved: false,
                  }
                }
              }}
              onPointerMove={handlePointerMove}
              onPointerUp={handlePointerUp}
              onPointerLeave={handlePointerUp}
              className={`${fillHeight ? 'h-full' : heightClass} w-full cursor-grab select-none active:cursor-grabbing`}
            >
              <defs>
                <pattern id={gridId} width="20" height="20" patternUnits="userSpaceOnUse">
                  <circle cx="1.2" cy="1.2" r="0.85" fill="var(--color-hairline-strong)" opacity="0.65" />
                </pattern>
                <filter id={shadowId} x="-30%" y="-30%" width="160%" height="160%">
                  <feDropShadow dx="0" dy="1.5" stdDeviation="2" floodColor="#1e293b" floodOpacity="0.18" />
                </filter>
              </defs>
              <rect width={sim.W} height={sim.H} fill={`url(#${gridId})`} pointerEvents="none" />

              <g transform={`translate(${sim.W / 2 + pan.x}, ${sim.H / 2 + pan.y}) scale(${zoom}) translate(${-sim.W / 2}, ${-sim.H / 2})`}>
                {/* Real Knowledge Graph Edges */}
                {sim.visibleEdges.map((edge) => {
                  const p1 = getPos(edge.source_id)
                  const p2 = getPos(edge.target_id)
                  const isEdgeSel = edge.id === selectedEdgeId
                  const isHypothesis = String(edge.status || '').toUpperCase() !== 'VERIFIED'
                  const isActive =
                    isEdgeSel ||
                    Boolean(focusNodeId && (edge.source_id === focusNodeId || edge.target_id === focusNodeId))
                  const isPathEdge =
                    hlEdgeSet.has(`${edge.source_id}|${edge.target_id}`) ||
                    hlEdgeSet.has(`${edge.target_id}|${edge.source_id}`)
                  const dimmed = Boolean(
                    (hasFocus && !isActive && !isPathEdge) || (hasHighlight && !isPathEdge && !isActive),
                  )
                  const mx = (p1.x + p2.x) / 2
                  const my = (p1.y + p2.y) / 2
                  const strokeCol = isEdgeSel
                    ? 'var(--color-primary)'
                    : isPathEdge
                      ? 'var(--color-semantic-success)'
                      : isHypothesis
                        ? 'var(--tint-warn-fg)'
                        : isActive
                          ? 'var(--color-primary)'
                          : 'var(--color-hairline-strong)'

                  return (
                    <g
                      key={edge.id}
                      onClick={(e) => {
                        e.stopPropagation()
                        onSelectEdge?.(isEdgeSel ? null : edge.id)
                      }}
                      className={onSelectEdge ? 'cursor-pointer' : ''}
                      style={{ opacity: dimmed ? 0.16 : isHypothesis ? 0.88 : 1, transition: 'opacity 140ms ease' }}
                    >
                      {onSelectEdge && (
                        <line x1={p1.x} y1={p1.y} x2={p2.x} y2={p2.y} stroke="transparent" strokeWidth={11} />
                      )}
                      <line
                        x1={p1.x}
                        y1={p1.y}
                        x2={p2.x}
                        y2={p2.y}
                        stroke={strokeCol}
                        strokeWidth={isEdgeSel ? 2.6 : isPathEdge ? 2.6 : isActive ? 1.85 : 1.15}
                        strokeDasharray={isHypothesis ? '4 2.5' : undefined}
                      />
                      {(isActive || isPathEdge) && (
                        <text
                          x={mx}
                          y={my - 4}
                          textAnchor="middle"
                          fontSize={8}
                          fontWeight={isPathEdge || isEdgeSel ? 600 : 500}
                          fill={isPathEdge ? 'var(--tint-success-fg)' : isEdgeSel ? 'var(--color-primary)' : 'var(--color-ink)'}
                          stroke="var(--color-surface-card)"
                          strokeWidth={3}
                          paintOrder="stroke"
                          pointerEvents="none"
                        >
                          {shortEdgeRel(edge.relation)}
                        </text>
                      )}
                    </g>
                  )
                })}

                {/* Adamic-Adar Predicted Hidden Links */}
                {sim.visiblePredictions.map((pred) => {
                  const p1 = getPos(pred.source_id)
                  const p2 = getPos(pred.target_id)
                  const isSel = pred.pair_key === selectedPredictionKey
                  const isHov = pred.pair_key === hoveredPredKey
                  const touchesFocus = Boolean(
                    focusNodeId && (pred.source_id === focusNodeId || pred.target_id === focusNodeId),
                  )
                  const dimmed = Boolean((hasFocus && !isSel && !touchesFocus) || (hasHighlight && !isSel))
                  const mx = (p1.x + p2.x) / 2
                  const my = (p1.y + p2.y) / 2
                  return (
                    <g
                      key={pred.pair_key}
                      onPointerEnter={() => setHoveredPredKey(pred.pair_key)}
                      onPointerLeave={() => setHoveredPredKey((prev) => (prev === pred.pair_key ? null : prev))}
                      onClick={(e) => {
                        e.stopPropagation()
                        onSelectPrediction?.(isSel ? null : pred)
                      }}
                      className="cursor-pointer"
                      style={{ opacity: dimmed ? 0.14 : isSel || isHov ? 1 : 0.72, transition: 'opacity 140ms ease' }}
                    >
                      <line x1={p1.x} y1={p1.y} x2={p2.x} y2={p2.y} stroke="transparent" strokeWidth={11} />
                      <line
                        x1={p1.x}
                        y1={p1.y}
                        x2={p2.x}
                        y2={p2.y}
                        stroke="var(--tint-purple-fg)"
                        strokeWidth={isSel || isHov ? 2.4 : 1.35}
                        strokeDasharray="5 3"
                      />
                      {(isSel || isHov || touchesFocus) && (
                        <text
                          x={mx}
                          y={my - 4}
                          textAnchor="middle"
                          fontSize={7.8}
                          fontWeight={600}
                          fill="var(--tint-purple-fg)"
                          stroke="var(--color-surface-card)"
                          strokeWidth={3}
                          paintOrder="stroke"
                          pointerEvents="none"
                        >
                          {Math.round(pred.predicted_probability * 100)}%?
                        </text>
                      )}
                    </g>
                  )
                })}

                {/* Nodes */}
                {sim.topNodes.map((n, idx) => {
                  const p = getPos(n.id)
                  const isSelected = n.id === selectedNodeId
                  const isHovered = n.id === hoveredNodeId
                  const isPathNode = hlNodeSet.has(n.id)
                  const isCenter = idx === 0
                  const dimmed = Boolean(
                    (hasFocus && !connectedSet.has(n.id) && !isPathNode) ||
                      (hasHighlight && !isPathNode && !connectedSet.has(n.id)),
                  )
                  const deg = sim.deg.get(n.id) || 0
                  const r = isPathNode
                    ? 11.5
                    : isCenter
                      ? 13
                      : isSelected || isHovered
                        ? 10
                        : Math.min(10, 6.5 + deg * 0.45)
                  const acc = nodeAccent(n, colorByCommunity, communityMap)
                  const shortLabel = n.label.length > 20 ? `${n.label.slice(0, 18)}…` : n.label
                  return (
                    <g
                      key={n.id}
                      onPointerEnter={() => setHoveredNodeId(n.id)}
                      onPointerLeave={() => setHoveredNodeId((prev) => (prev === n.id ? null : prev))}
                      onPointerDown={(e) => {
                        e.stopPropagation()
                        dragStateRef.current = {
                          mode: 'node',
                          nodeId: n.id,
                          startClient: { x: e.clientX, y: e.clientY },
                          startVal: { ...p },
                          moved: false,
                        }
                      }}
                      className="cursor-pointer"
                      style={{ opacity: dimmed ? 0.22 : 1, transition: 'opacity 140ms ease' }}
                    >
                      {(isSelected || isHovered || isCenter || isPathNode) && (
                        <circle cx={p.x} cy={p.y} r={r + 5} fill={isPathNode ? 'var(--tint-success-bg)' : acc.ring} />
                      )}
                      <circle
                        cx={p.x}
                        cy={p.y}
                        r={r}
                        fill={acc.fill}
                        stroke={
                          isPathNode
                            ? 'var(--color-semantic-success)'
                            : isSelected
                              ? 'var(--color-ink)'
                              : 'var(--color-surface-card)'
                        }
                        strokeWidth={isPathNode ? 2.4 : isSelected ? 2.2 : 1.7}
                        filter={`url(#${shadowId})`}
                      />
                      <text
                        x={p.x}
                        y={p.y + r + 11}
                        textAnchor="middle"
                        fontSize={isCenter || isSelected || isHovered ? 9.5 : 8.5}
                        fontWeight={isCenter || isSelected || isHovered ? 600 : 500}
                        fill="var(--color-ink)"
                        stroke="var(--color-surface-card)"
                        strokeWidth={3.4}
                        paintOrder="stroke"
                        pointerEvents="none"
                      >
                        {shortLabel}
                      </text>
                    </g>
                  )
                })}
              </g>
            </svg>

            {/* Floating Canvas Controls (Top Right) */}
            <div
              className="surface-popover absolute top-2.5 right-2.5 flex items-center gap-0.5 p-0.5"
              style={{ borderRadius: 'var(--radius-sm)' }}
            >
              <button
                type="button"
                onClick={() => setZoom((z) => Math.min(2.5, Number((z + 0.2).toFixed(2))))}
                className="agy-menu-item grid h-6 w-6 place-items-center"
                style={{ color: 'var(--color-body)', borderRadius: 'var(--radius-xs)' }}
                title={vi ? 'Phóng to' : 'Zoom in'}
              >
                <Plus className="h-3 w-3" />
              </button>
              <button
                type="button"
                onClick={() => setZoom((z) => Math.max(0.55, Number((z - 0.2).toFixed(2))))}
                className="agy-menu-item grid h-6 w-6 place-items-center"
                style={{ color: 'var(--color-body)', borderRadius: 'var(--radius-xs)' }}
                title={vi ? 'Thu nhỏ' : 'Zoom out'}
              >
                <Minus className="h-3 w-3" />
              </button>
              <button
                type="button"
                onClick={() => {
                  setZoom(1)
                  setPan({ x: 0, y: 0 })
                  setDraggedPos({})
                }}
                className="agy-menu-item grid h-6 w-6 place-items-center"
                style={{ color: 'var(--color-body)', borderRadius: 'var(--radius-xs)' }}
                title={vi ? 'Đặt lại góc nhìn' : 'Reset view'}
              >
                <RotateCcw className="h-3 w-3" />
              </button>
              {onOpenFullModal && (
                <button
                  type="button"
                  onClick={onOpenFullModal}
                  className="agy-menu-item grid h-6 w-6 place-items-center"
                  style={{ color: 'var(--color-body)', borderRadius: 'var(--radius-xs)' }}
                  title={vi ? 'Mở studio đồ thị toàn màn hình' : 'Open full-screen Graph Studio'}
                >
                  <Maximize2 className="h-3 w-3" />
                </button>
              )}
            </div>
          </div>

          {/* Legend & Gesture Hint */}
          <div
            className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-t px-3 py-1.5 text-[10.5px]"
            style={{ borderColor: 'var(--color-hairline)', color: 'var(--color-muted)' }}
          >
            <div className="flex flex-wrap items-center gap-2.5">
              {colorByCommunity ? (
                <span className="inline-flex items-center gap-1.5 font-medium" style={{ color: 'var(--color-body)' }}>
                  <span className="inline-flex -space-x-1">
                    {COMMUNITY_COLORS.slice(0, 4).map((c, idx) => (
                      <span key={idx} className="h-2 w-2 rounded-full border border-white" style={{ background: c.fill }} />
                    ))}
                  </span>
                  <span>{vi ? 'Màu theo cụm cộng đồng' : 'Colored by cluster'}</span>
                </span>
              ) : (
                [
                  ['Person', vi ? 'Cá nhân' : 'Person'],
                  ['Org', vi ? 'Tổ chức' : 'Org'],
                  ['Event', vi ? 'Sự kiện' : 'Event'],
                ].map(([k, lbl]) => (
                  <span key={k} className="inline-flex items-center gap-1">
                    <span className="h-2 w-2 rounded-full" style={{ background: nodeAccent({ id: '', workspace_id: '', type: k, label: '', normalized_label: '', confidence: 1, claims: [] }).fill }} />
                    <span>{lbl}</span>
                  </span>
                ))
              )}
              {showPredictions && sim.visiblePredictions.length > 0 && (
                <span className="inline-flex items-center gap-1" style={{ color: 'var(--tint-purple-fg)' }}>
                  <span className="inline-block w-3 border-t-2 border-dashed" style={{ borderColor: 'var(--tint-purple-fg)' }} />
                  <span>{vi ? 'Dự đoán ẩn' : 'Predicted'}</span>
                </span>
              )}
            </div>
            <span className="hidden sm:inline">
              {onSelectEdge
                ? vi
                  ? 'Bấm nút/cạnh · Cuộn phóng to'
                  : 'Click node/edge · Scroll zoom'
                : vi
                  ? 'Kéo nút · Cuộn phóng to'
                  : 'Drag nodes · Scroll zoom'}
            </span>
          </div>
        </>
      )}
    </div>
  )
}
