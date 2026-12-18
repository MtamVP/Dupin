import { useEffect, useMemo, useState } from 'react'
import {
  ArrowRight,
  BookOpen,
  Calendar,
  Check,
  CheckCircle2,
  ChevronDown,
  ClipboardCopy,
  Download,
  ExternalLink,
  Eye,
  FileSpreadsheet,
  FileText,
  GitBranch,
  GitMerge,
  Globe,
  LayoutGrid,
  Link2,
  Loader2,
  Lock,
  Maximize2,
  Network,
  Pencil,
  Plug,
  Plus,
  RefreshCw,
  Scale,
  Search,
  ShieldCheck,
  Sparkles,
  Table2,
  Trash2,
  User,
  Users,
  X,
} from 'lucide-react'
import { api } from '../api'
import { safeExternalUrl } from '../utils'
import { InteractiveGraph } from './InteractiveGraph'
import type {
  AuditedSourceItem,
  ChatMessage,
  CrossWorkspaceLink,
  DossierItem,
  EvidenceSearchHit,
  EvidenceSnapshotItem,
  GlobalGraphData,
  GraphEdgeItem,
  GraphIntelligenceData,
  GraphNodeItem,
  GraphSnapshotData,
  HiddenPathResult,
  HypothesisItem,
  Lang,
  McpActivityEvent,
  PredictedHiddenLink,
  SavedExportFile,
  Workspace,
} from '../types'

interface Props {
  lang: Lang
  workspace: Workspace | null
  dossierItems: DossierItem[]
  graphSnapshot: GraphSnapshotData | null
  messages: ChatMessage[]
  mcpEvents: McpActivityEvent[]
  autoSync: boolean
  onToggleAutoSync: () => void
  onRefreshNow: () => Promise<void>
  onOpenGraphModal: () => void
  onOpenIntegrations: () => void
  onSwitchToChat: () => void
  onSelectWorkspace?: (workspaceId: string) => void
  onShowToast: (msg: string) => void
}

type EpistemicFilter = 'ALL' | 'FACT' | 'INFERENCE' | 'VERIFY'
type NodeTypeFilter = 'ALL' | 'Person' | 'Org' | 'Event' | 'OTHER'

function detectEpistemicTag(value: string): 'FACT' | 'INFERENCE' | 'VERIFY' | 'NONE' {
  const up = String(value || '').toUpperCase()
  if (up.includes('[CẦN XÁC MINH]') || up.includes('[NEEDS VERIFICATION]') || up.includes('[UNVERIFIED]')) {
    return 'VERIFY'
  }
  if (up.includes('[SUY LUẬN]') || up.includes('[INFERENCE]')) {
    return 'INFERENCE'
  }
  if (up.includes('[SỰ THẬT]') || up.includes('[FACT]') || up.includes('[VERIFIED]')) {
    return 'FACT'
  }
  return 'NONE'
}

function stripEpistemicTag(value: string): string {
  return String(value || '')
    .replace(/^\[(?:SỰ THẬT|SUY LUẬN|CẦN XÁC MINH|FACT|INFERENCE|NEEDS VERIFICATION|VERIFIED|UNVERIFIED)\]\s*/i, '')
    .trim()
}

function getMonogram(name: string): string {
  const cleaned = name
    .replace(/^(?:chuyên án|hồ sơ|điều tra|osint|case)\s*[:\-]?\s*/i, '')
    .replace(/\b(?:pgs|ts|gs|ths|ds|bs|ông|bà)\b\.?\s*/gi, '')
    .trim()
  const words = cleaned.split(/[\s\-_,]+/).filter(Boolean)
  if (words.length === 0) return 'DP'
  if (words.length === 1) return words[0].slice(0, 2).toUpperCase()
  return `${words[0][0]}${words[words.length - 1][0]}`.toUpperCase()
}

function formatHostname(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, '')
  } catch {
    return url.slice(0, 32)
  }
}

function cleanPreviewText(raw: string): string {
  return String(raw || '')
    .replace(/^\s*#{1,6}\s+/gm, '')
    .replace(/^\s*>\s+/gm, '')
    .replace(/\*\*([^*\n]+)\*\*/g, '$1')
    .replace(/__([^_\n]+)__/g, '$1')
    .replace(/`([^`\n]+)`/g, '$1')
    .replace(/\s+/g, ' ')
    .trim()
}

function formatCompactUrl(rawUrl: string): string {
  const s = String(rawUrl || '').trim()
  if (!s) return ''
  try {
    const u = new URL(s)
    const host = u.hostname.replace(/^www\./, '')
    let decodedPath = u.pathname
    try {
      decodedPath = decodeURIComponent(u.pathname)
    } catch {
      // keep raw path if malformed escape sequence
    }
    const segs = decodedPath.split('/').filter(Boolean)
    const tail = segs.length > 0 ? segs[segs.length - 1] : ''
    if (!tail) return host
    const shortTail = tail.length > 28 ? `${tail.slice(0, 26)}…` : tail
    return `${host}/${shortTail}`
  } catch {
    return s.length > 40 ? `${s.slice(0, 38)}…` : s
  }
}

function formatDocTypeLabel(docType: string): string {
  switch (String(docType || '').toLowerCase()) {
    case 'pdf_ocr':
      return 'PDF OCR'
    case 'pdf':
      return 'PDF'
    case 'xlsx':
    case 'xls':
      return 'Excel'
    case 'html':
    case 'web':
      return 'Web'
    default:
      return String(docType || 'DOC').toUpperCase()
  }
}

function classifyClientSourceTier(rawUrl: string): { tier: 'official' | 'press' | 'general' | 'aggregator' | 'junk'; rank: number } {
  const s = String(rawUrl || '').trim()
  if (!s) return { tier: 'junk', rank: 5 }
  try {
    const u = new URL(s)
    const host = u.hostname.toLowerCase().replace(/^www\./, '')
    const path = u.pathname.toLowerCase()
    if (
      !host ||
      host === 'localhost' ||
      host === '127.0.0.1' ||
      (host.endsWith('google.com') && (path === '/goto' || path === '/url')) ||
      host === 'webcache.googleusercontent.com' ||
      (host.endsWith('bing.com') && path.startsWith('/ck/'))
    ) {
      return { tier: 'junk', rank: 5 }
    }
    if (
      host.endsWith('.gov.vn') ||
      host.endsWith('.edu.vn') ||
      host.endsWith('.gov') ||
      host.endsWith('.edu') ||
      host === 'chinhphu.vn' ||
      host.endsWith('.chinhphu.vn') ||
      host === 'nifm.org.vn' ||
      host === 'orcid.org' ||
      host === 'openalex.org' ||
      host === 'doi.org'
    ) {
      return { tier: 'official', rank: 1 }
    }
    if (
      ['tuoitre.vn', 'vnexpress.net', 'thanhnien.vn', 'nhandan.vn', 'dantri.com.vn', 'vietnamnet.vn', 'sggp.org.vn', 'danviet.vn', 'vietstock.vn', 'cafef.vn', 'ovid.com', 'scholar.google.com', 'medpharmres.com', 'jprdi.vn', 'tapchikiemnghiem.vn', 'duocdienvietnam.com', 'vietnamhoinhap.vn'].some(
        (d) => host === d || host.endsWith(`.${d}`),
      )
    ) {
      return { tier: 'press', rank: 2 }
    }
    if (
      ['masothue.com', 'hosocongty.vn', 'tratencongty.com', 'dauthau.asia', 'scribd.com', 'studocu.vn', 'studocu.com', 'pdfcoffee.com', '123docz.net', 'tailieu.vn', 'facebook.com', 'fb.com', 'linkedin.com'].some(
        (d) => host === d || host.endsWith(`.${d}`),
      )
    ) {
      return { tier: 'aggregator', rank: 4 }
    }
    return { tier: 'general', rank: 3 }
  } catch {
    return { tier: 'junk', rank: 5 }
  }
}

function formatRelativeTime(iso: string, lang: Lang): string {
  const ts = Date.parse(iso)
  if (Number.isNaN(ts)) return ''
  const diffSec = Math.max(0, Math.floor((Date.now() - ts) / 1000))
  if (diffSec < 10) return lang === 'vi' ? 'vừa xong' : 'just now'
  if (diffSec < 60) return `${diffSec}s`
  const diffMin = Math.floor(diffSec / 60)
  if (diffMin < 60) return `${diffMin}m`
  const diffHr = Math.floor(diffMin / 60)
  if (diffHr < 24) return `${diffHr}h`
  return new Date(ts).toLocaleDateString(lang === 'vi' ? 'vi-VN' : 'en-US')
}

function nodeTypePillStyle(type: string): { bg: string; fg: string } {
  switch (type) {
    case 'Person':
      return { bg: 'var(--tint-primary-bg)', fg: 'var(--tint-primary-fg)' }
    case 'Org':
      return { bg: 'var(--tint-info-bg)', fg: 'var(--tint-info-fg)' }
    case 'Event':
      return { bg: 'var(--tint-warn-bg)', fg: 'var(--tint-warn-fg)' }
    case 'Location':
      return { bg: 'var(--tint-success-bg)', fg: 'var(--tint-success-fg)' }
    case 'TechnicalArtifact':
      return { bg: 'var(--tint-purple-bg)', fg: 'var(--tint-purple-fg)' }
    default:
      return { bg: 'var(--color-canvas-soft)', fg: 'var(--color-muted)' }
  }
}

function nodeTypeLabel(type: string, vi: boolean): string {
  if (!vi) return type
  switch (type) {
    case 'Person':
      return 'Cá nhân'
    case 'Org':
      return 'Tổ chức'
    case 'Event':
      return 'Sự kiện'
    case 'Location':
      return 'Địa điểm'
    case 'TechnicalArtifact':
      return 'Tài liệu'
    default:
      return type
  }
}

export function McpDashboard({
  lang,
  workspace,
  dossierItems,
  graphSnapshot,
  messages,
  mcpEvents,
  autoSync,
  onToggleAutoSync,
  onRefreshNow,
  onOpenGraphModal: _onOpenGraphModal,
  onOpenIntegrations,
  onSwitchToChat,
  onSelectWorkspace,
  onShowToast,
}: Props) {
  const vi = lang === 'vi'
  const wsId = workspace?.id || null

  const [searchQuery, setSearchQuery] = useState('')
  const [epistemicFilter, setEpistemicFilter] = useState<EpistemicFilter>('ALL')
  const [subjectFilter, setSubjectFilter] = useState<string>('ALL')
  const [nodeTypeFilter, setNodeTypeFilter] = useState<NodeTypeFilter>('ALL')
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null)
  const [dossierViewMode, setDossierViewMode] = useState<'cards' | 'table'>('cards')

  const [exportMenuOpen, setExportMenuOpen] = useState(false)
  const [refreshing, setRefreshing] = useState(false)
  const [exportingKind, setExportingKind] = useState<string | null>(null)

  const [savedExports, setSavedExports] = useState<SavedExportFile[]>([])
  const [previewPdf, setPreviewPdf] = useState<SavedExportFile | null>(null)
  const [crossLinks, setCrossLinks] = useState<CrossWorkspaceLink[]>([])
  const [evidenceSnapshots, setEvidenceSnapshots] = useState<EvidenceSnapshotItem[]>([])
  const [archivingUrl, setArchivingUrl] = useState<string | null>(null)

  const [addFormOpen, setAddFormOpen] = useState(false)
  const [newKey, setNewKey] = useState('')
  const [newVal, setNewVal] = useState('')
  const [newUrl, setNewUrl] = useState('')
  const [newSubject, setNewSubject] = useState('')
  const [newRelation, setNewRelation] = useState('')
  const [newPrefix, setNewPrefix] = useState<'[SỰ THẬT]' | '[CẦN XÁC MINH]' | ''>('[CẦN XÁC MINH]')
  const [savingNew, setSavingNew] = useState(false)

  const [editingId, setEditingId] = useState<string | null>(null)
  const [editKey, setEditKey] = useState('')
  const [editVal, setEditVal] = useState('')

  const [confirmDeleteNodeId, setConfirmDeleteNodeId] = useState<string | null>(null)
  const [confirmDeleteEdgeId, setConfirmDeleteEdgeId] = useState<string | null>(null)

  const [graphScope, setGraphScope] = useState<'workspace' | 'global'>('workspace')
  const [globalGraph, setGlobalGraph] = useState<GlobalGraphData | null>(null)
  const [loadingGlobalGraph, setLoadingGlobalGraph] = useState(false)
  const [pathSource, setPathSource] = useState('')
  const [pathTarget, setPathTarget] = useState('')
  const [pathResult, setPathResult] = useState<HiddenPathResult | null>(null)
  const [findingPath, setFindingPath] = useState(false)
  const [activePathIdx, setActivePathIdx] = useState(0)
  const [mergeTargetId, setMergeTargetId] = useState('')
  const [mergingNode, setMergingNode] = useState(false)
  const [yearFilter, setYearFilter] = useState<string | null>(null)
  const [hypotheses, setHypotheses] = useState<HypothesisItem[]>([])
  const [newHypoOpen, setNewHypoOpen] = useState(false)
  const [newHypoStmt, setNewHypoStmt] = useState('')
  const [newHypoStatus, setNewHypoStatus] = useState<'OPEN' | 'SUPPORTED' | 'REFUTED' | 'INCONCLUSIVE'>('OPEN')
  const [savingHypo, setSavingHypo] = useState(false)
  const [ragQuery, setRagQuery] = useState('')
  const [ragHits, setRagHits] = useState<EvidenceSearchHit[]>([])
  const [ragSearching, setRagSearching] = useState(false)
  const [ragSearched, setRagSearched] = useState(false)
  const [sourcesModalOpen, setSourcesModalOpen] = useState(false)
  const [auditedSources, setAuditedSources] = useState<AuditedSourceItem[]>([])
  const [loadingSources, setLoadingSources] = useState(false)
  const [checkingLiveSources, setCheckingLiveSources] = useState(false)
  const [pruningSources, setPruningSources] = useState(false)
  const [sourceTierFilter, setSourceTierFilter] = useState<'ALL' | 'official' | 'press' | 'aggregator' | 'problem'>('ALL')

  const [graphIntel, setGraphIntel] = useState<GraphIntelligenceData | null>(null)
  const [loadingGraphIntel, setLoadingGraphIntel] = useState(false)
  const [showPredictions, setShowPredictions] = useState(true)
  const [colorByCommunity, setColorByCommunity] = useState(false)
  const [selectedEdgeId, setSelectedEdgeId] = useState<string | null>(null)
  const [selectedPrediction, setSelectedPrediction] = useState<PredictedHiddenLink | null>(null)
  const [fullGraphOpen, setFullGraphOpen] = useState(false)
  const [studioTab, setStudioTab] = useState<'inspector' | 'predictions' | 'verify'>('inspector')
  const [verifyingEdgeId, setVerifyingEdgeId] = useState<string | null>(null)
  const [creatingHypothesisKey, setCreatingHypothesisKey] = useState<string | null>(null)

  const nodes = graphSnapshot?.nodes || []
  const edges = graphSnapshot?.edges || []

  const displayedNodes: GraphNodeItem[] = useMemo(() => {
    if (graphScope === 'global' && globalGraph) {
      return globalGraph.nodes.map((n) => ({
        id: n.id,
        workspace_id: n.workspace_id,
        type: n.type,
        label: n.label,
        normalized_label: n.label.toLowerCase(),
        summary: n.workspace_names?.join(', ') || n.summary || '',
        confidence: n.confidence,
        claims: [],
      }))
    }
    return nodes
  }, [graphScope, globalGraph, nodes])

  const displayedEdges: GraphEdgeItem[] = useMemo(() => {
    if (graphScope === 'global' && globalGraph) {
      return globalGraph.edges.map((e) => ({
        id: e.id,
        workspace_id: e.workspace_id,
        source_id: e.source_id,
        target_id: e.target_id,
        relation: e.relation,
        confidence: e.confidence,
        status: e.status,
        evidence_quote: e.evidence_quote,
        source_url: e.source_url,
      }))
    }
    return edges
  }, [graphScope, globalGraph, edges])

  const activeHighlightedPath = pathResult?.paths?.[activePathIdx] || null
  const highlightedNodeIds = useMemo(
    () => (activeHighlightedPath ? activeHighlightedPath.node_ids : []),
    [activeHighlightedPath],
  )
  const highlightedEdgeKeys = useMemo(() => {
    if (!activeHighlightedPath) return []
    return activeHighlightedPath.steps.map((s) => `${s.from_id}|${s.to_id}`)
  }, [activeHighlightedPath])

  async function refreshExports(id: string | null) {
    if (!id) {
      setSavedExports([])
      return
    }
    try {
      const res = await api.listWorkspaceExports(id)
      setSavedExports(res.exports || [])
    } catch {
      setSavedExports([])
    }
  }

  async function refreshCrossLinks(id: string | null) {
    if (!id) {
      setCrossLinks([])
      return
    }
    try {
      const res = await api.getCrossWorkspaceLinks(id, 12)
      setCrossLinks(res.links || [])
    } catch {
      setCrossLinks([])
    }
  }

  async function refreshEvidence(id: string | null) {
    if (!id) {
      setEvidenceSnapshots([])
      return
    }
    try {
      const res = await api.listWorkspaceEvidence(id)
      setEvidenceSnapshots(res.snapshots || [])
    } catch {
      setEvidenceSnapshots([])
    }
  }

  async function refreshHypotheses(id: string | null) {
    if (!id) {
      setHypotheses([])
      return
    }
    try {
      const res = await api.listHypotheses(id)
      setHypotheses(res.hypotheses || [])
    } catch {
      setHypotheses([])
    }
  }

  async function refreshGlobalGraph() {
    setLoadingGlobalGraph(true)
    try {
      const g = await api.getGlobalGraph(240)
      setGlobalGraph(g)
    } catch (err) {
      onShowToast(err instanceof Error ? err.message : vi ? 'Không tải được đồ thị toàn cục' : 'Failed to load global graph')
    } finally {
      setLoadingGlobalGraph(false)
    }
  }

  async function refreshGraphIntelligence(id: string | null, scope: 'workspace' | 'global' = graphScope) {
    if (!id) {
      setGraphIntel(null)
      return
    }
    setLoadingGraphIntel(true)
    try {
      const intel = await api.getGraphIntelligence(id, scope, 12)
      setGraphIntel(intel)
    } catch {
      setGraphIntel(null)
    } finally {
      setLoadingGraphIntel(false)
    }
  }

  useEffect(() => {
    refreshExports(wsId).catch(() => undefined)
  }, [wsId, dossierItems.length, mcpEvents.length])

  useEffect(() => {
    refreshCrossLinks(wsId).catch(() => undefined)
    refreshEvidence(wsId).catch(() => undefined)
    refreshHypotheses(wsId).catch(() => undefined)
  }, [wsId, nodes.length, dossierItems.length])

  useEffect(() => {
    refreshGraphIntelligence(wsId, graphScope).catch(() => undefined)
  }, [wsId, graphScope, nodes.length, edges.length])

  useEffect(() => {
    if (graphScope === 'global' && !globalGraph) {
      refreshGlobalGraph().catch(() => undefined)
    }
  }, [graphScope])

  useEffect(() => {
    setMergeTargetId('')
  }, [selectedNodeId])

  useEffect(() => {
    setYearFilter(null)
    setPathResult(null)
    setSourcesModalOpen(false)
    setAuditedSources([])
    setSelectedEdgeId(null)
    setSelectedPrediction(null)
    setFullGraphOpen(false)
    setStudioTab('inspector')
  }, [wsId])

  const latestEvent = mcpEvents[0] || null
  const isLiveRecent = useMemo(() => {
    if (!latestEvent) return false
    const ts = Date.parse(latestEvent.timestamp)
    return !Number.isNaN(ts) && Date.now() - ts < 120_000
  }, [latestEvent])

  const dossierStats = useMemo(() => {
    let fact = 0
    let inference = 0
    let verify = 0
    for (const it of dossierItems) {
      const tag = detectEpistemicTag(it.field_value)
      if (tag === 'FACT') fact++
      else if (tag === 'INFERENCE') inference++
      else if (tag === 'VERIFY') verify++
    }
    const pct = dossierItems.length > 0 ? Math.round((fact / dossierItems.length) * 100) : 0
    return { total: dossierItems.length, fact, inference, verify, pct }
  }, [dossierItems])

  const entityTypeBreakdown = useMemo(() => {
    let person = 0
    let org = 0
    let event = 0
    for (const n of nodes) {
      if (n.type === 'Person') person++
      else if (n.type === 'Org') org++
      else if (n.type === 'Event') event++
    }
    return { person, org, event, other: Math.max(0, nodes.length - person - org - event) }
  }, [nodes])

  const uniqueSources = useMemo(() => {
    const map = new Map<string, { url: string; label: string; origin: string; tier: string; rank: number; count: number }>()
    const addUrl = (raw: string | undefined, label: string, origin: string) => {
      const safe = safeExternalUrl(raw)
      if (!safe) return
      const cls = classifyClientSourceTier(safe)
      if (cls.tier === 'junk') return
      const key = safe.split('#')[0].replace(/\/+$/, '').toLowerCase()
      const existing = map.get(key)
      if (!existing) {
        map.set(key, {
          url: safe,
          label: label || formatHostname(safe),
          origin,
          tier: cls.tier,
          rank: cls.rank,
          count: 1,
        })
      } else {
        existing.count += 1
      }
    }
    for (const d of dossierItems) addUrl(d.source_url, d.field_key, 'Dossier')
    for (const e of edges) addUrl(e.source_url, e.relation, 'Graph')
    for (const m of messages) {
      for (const s of m.payload?.discovered_sources || m.payload?.sources || []) {
        addUrl(s.url, s.title || '', 'Report')
      }
    }
    return Array.from(map.values()).sort((a, b) => a.rank - b.rank || b.count - a.count)
  }, [dossierItems, edges, messages])

  const uniqueSubjects = useMemo(() => {
    const names = new Set<string>()
    for (const it of dossierItems) {
      const s = (it.subject_name || '').trim()
      if (s) names.add(s)
    }
    return Array.from(names)
  }, [dossierItems])

  const degreeMap = useMemo(() => {
    const m = new Map<string, number>()
    for (const n of nodes) m.set(n.id, 0)
    for (const e of edges) {
      m.set(e.source_id, (m.get(e.source_id) || 0) + 1)
      m.set(e.target_id, (m.get(e.target_id) || 0) + 1)
    }
    return m
  }, [nodes, edges])

  const filteredNodes = useMemo(() => {
    return nodes
      .filter((n) => {
        if (nodeTypeFilter === 'ALL') return true
        if (nodeTypeFilter === 'OTHER') return !['Person', 'Org', 'Event'].includes(n.type)
        return n.type === nodeTypeFilter
      })
      .slice()
      .sort((a, b) => (degreeMap.get(b.id) || 0) - (degreeMap.get(a.id) || 0))
  }, [nodes, nodeTypeFilter, degreeMap])

  const displayedNodeMap = useMemo(
    () => new Map(displayedNodes.map((n) => [n.id, n])),
    [displayedNodes],
  )

  const selectedNode: GraphNodeItem | null = useMemo(
    () => displayedNodes.find((n) => n.id === selectedNodeId) || null,
    [displayedNodes, selectedNodeId],
  )

  const selectedEdge: GraphEdgeItem | null = useMemo(
    () => displayedEdges.find((e) => e.id === selectedEdgeId) || null,
    [displayedEdges, selectedEdgeId],
  )

  const selectedNodeEdges = useMemo(() => {
    if (!selectedNode) return [] as Array<{ edge: GraphEdgeItem; other: GraphNodeItem | undefined; dir: 'out' | 'in' }>
    const out: Array<{ edge: GraphEdgeItem; other: GraphNodeItem | undefined; dir: 'out' | 'in' }> = []
    for (const e of displayedEdges) {
      if (e.source_id === selectedNode.id) out.push({ edge: e, other: displayedNodeMap.get(e.target_id), dir: 'out' })
      else if (e.target_id === selectedNode.id) out.push({ edge: e, other: displayedNodeMap.get(e.source_id), dir: 'in' })
    }
    return out
  }, [selectedNode, displayedNodes, displayedEdges, displayedNodeMap])

  function handleSelectNodeClean(nodeId: string | null) {
    setSelectedNodeId(nodeId)
    if (nodeId) {
      setSelectedEdgeId(null)
      setSelectedPrediction(null)
      setStudioTab('inspector')
    }
  }

  function handleSelectEdgeClean(edgeId: string | null) {
    setSelectedEdgeId(edgeId)
    if (edgeId) {
      setSelectedNodeId(null)
      setSelectedPrediction(null)
      setStudioTab('inspector')
    }
  }

  function handleSelectPredictionClean(pred: PredictedHiddenLink | null) {
    setSelectedPrediction(pred)
    if (pred) {
      setSelectedNodeId(null)
      setSelectedEdgeId(null)
      setStudioTab('inspector')
    }
  }

  const timelineMilestones = useMemo(() => {
    const yearHits = new Map<string, number>()
    const rx = /\b(19[7-9]\d|20[0-3]\d)\b/g
    for (const it of dossierItems) {
      const text = `${it.field_key} ${it.field_value}`
      const seenInItem = new Set<string>()
      for (const m of text.matchAll(rx)) {
        if (m[1]) seenInItem.add(m[1])
      }
      seenInItem.forEach((yr) => yearHits.set(yr, (yearHits.get(yr) || 0) + 1))
    }
    for (const e of edges) {
      if (!e.evidence_quote) continue
      const seenInEdge = new Set<string>()
      for (const m of e.evidence_quote.matchAll(rx)) {
        if (m[1]) seenInEdge.add(m[1])
      }
      seenInEdge.forEach((yr) => {
        if (!yearHits.has(yr)) yearHits.set(yr, 1)
      })
    }
    return Array.from(yearHits.entries())
      .map(([year, count]) => ({ year, count }))
      .sort((a, b) => a.year.localeCompare(b.year))
  }, [dossierItems, edges])

  const filteredDossier = useMemo(() => {
    const q = searchQuery.trim().toLowerCase()
    const nodeLbl = selectedNode?.label.trim().toLowerCase() || ''
    return dossierItems.filter((it) => {
      if (epistemicFilter !== 'ALL' && detectEpistemicTag(it.field_value) !== epistemicFilter) {
        return false
      }
      if (subjectFilter === 'PRIMARY' && (it.subject_name || '').trim()) return false
      if (subjectFilter !== 'ALL' && subjectFilter !== 'PRIMARY') {
        if ((it.subject_name || '').trim() !== subjectFilter) return false
      }
      if (yearFilter) {
        const hayYear = `${it.field_key} ${it.field_value}`
        if (!new RegExp(`\\b${yearFilter}\\b`).test(hayYear)) return false
      }
      if (nodeLbl) {
        const hayNode = `${it.field_key} ${it.field_value} ${it.subject_name || ''}`.toLowerCase()
        if (!hayNode.includes(nodeLbl)) return false
      }
      if (q) {
        const hay = `${it.field_key} ${it.field_value} ${it.subject_name || ''} ${it.source_url || ''}`.toLowerCase()
        if (!hay.includes(q)) return false
      }
      return true
    })
  }, [dossierItems, epistemicFilter, subjectFilter, yearFilter, selectedNode, searchQuery])

  const recentReports = useMemo(() => {
    return messages
      .filter((m) => m.role === 'assistant')
      .slice(-3)
      .reverse()
  }, [messages])

  const evidenceByUrl = useMemo(() => {
    const m = new Map<string, EvidenceSnapshotItem>()
    for (const snap of evidenceSnapshots) {
      const key = (snap.canonical_url || snap.source_url || '').replace(/\/+$/, '').toLowerCase()
      if (key && !m.has(key)) m.set(key, snap)
    }
    return m
  }, [evidenceSnapshots])

  const matchedExports = useMemo(() => savedExports.filter((x) => x.matched), [savedExports])
  const latestMatchedPdf = matchedExports[0] || savedExports[0] || null

  async function copyText(text: string, toastOk: string) {
    try {
      await navigator.clipboard.writeText(text)
      onShowToast(toastOk)
    } catch {
      onShowToast(vi ? 'Không copy được vào bộ nhớ tạm' : 'Clipboard copy failed')
    }
  }

  async function handleCopyMcpConfig() {
    try {
      const cfg = await api.getMcpConfig()
      await copyText(
        cfg.codex_cursor_config || JSON.stringify({ mcpServers: { dupin: { url: cfg.http_endpoint, transport: 'http' } } }, null, 2),
        vi ? 'Đã copy cấu hình HTTP MCP' : 'Copied HTTP MCP config',
      )
    } catch {
      onOpenIntegrations()
    }
  }

  function handleCopyFollowupPrompt() {
    if (!wsId) return
    const openVerify = dossierItems
      .filter((d) => detectEpistemicTag(d.field_value) === 'VERIFY')
      .slice(0, 8)
      .map((d, idx) => `${idx + 1}. ${d.field_key}: ${d.field_value}`)
      .join('\n')

    const text = vi
      ? [
          `Tiếp tục kiểm tra hồ sơ qua Dupin MCP:`,
          `- workspace_id: "${wsId}"`,
          `- Tên hồ sơ: "${workspace?.name || ''}"`,
          `- Hiện có: ${dossierItems.length} mục đã lưu (${dossierStats.fact} đã xác nhận, ${dossierStats.verify} cần kiểm tra), ${nodes.length} thực thể / ${edges.length} liên kết.`,
          openVerify ? `\nCác mục [CẦN XÁC MINH] cần đối chiếu thêm:\n${openVerify}` : '',
          `\nLưu ý: Đọc tài liệu gốc bằng dupin_batch_pipeline / dupin_read_doc_cached (exact_word=true), lưu vào dupin_save_dossier + dupin_upsert_graph_batch, đồng bộ qua dupin_sync_chat_turn và chạy dupin_compile_case_dossier để xuất PDF.`,
        ]
          .filter(Boolean)
          .join('\n')
      : [
          `Continue checking this case via Dupin MCP:`,
          `- workspace_id: "${wsId}"`,
          `- Case: "${workspace?.name || ''}"`,
          `- Current state: ${dossierItems.length} saved items (${dossierStats.fact} verified, ${dossierStats.verify} to check), ${nodes.length} entities / ${edges.length} links.`,
          openVerify ? `\nOpen items to verify first:\n${openVerify}` : '',
          `\nNote: Use dupin_batch_pipeline / dupin_read_doc_cached (exact_word=true), save via dupin_save_dossier + dupin_upsert_graph_batch, sync via dupin_sync_chat_turn, and run dupin_compile_case_dossier to export PDF.`,
        ]
          .filter(Boolean)
          .join('\n')

    copyText(text, vi ? 'Đã copy lệnh giao việc cho Agent' : 'Copied Agent handoff prompt')
  }

  async function triggerExport(kind: 'ai-pdf' | 'ai-html' | 'ai-docx' | 'xlsx' | 'json') {
    if (!wsId) return
    setExportMenuOpen(false)
    const params = new URLSearchParams({ verified_only: 'true', deep_read: 'true' })
    let endpoint = kind as string
    if (kind === 'ai-html') {
      endpoint = 'html'
      params.set('use_ai', 'true')
    } else if (kind === 'ai-docx') {
      endpoint = 'docx'
      params.set('use_ai', 'true')
    }
    const url = `/api/workspaces/${wsId}/export/${endpoint}?${params.toString()}`
    if (kind === 'ai-pdf' || kind === 'ai-docx') {
      setExportingKind(kind)
      try {
        const resp = await fetch(url)
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
        const cdisp = resp.headers.get('Content-Disposition') || ''
        const m = cdisp.match(/filename="([^"]+)"/)
        const ext = kind === 'ai-docx' ? 'docx' : 'pdf'
        const fname = m?.[1] || `Ho_So_${wsId.slice(0, 8)}.${ext}`
        const blob = await resp.blob()
        const dlUrl = URL.createObjectURL(blob)
        const a = document.createElement('a')
        a.href = dlUrl
        a.download = fname
        document.body.appendChild(a)
        a.click()
        a.remove()
        URL.revokeObjectURL(dlUrl)
        onShowToast(vi ? `Đã tải ${fname}` : `Downloaded ${fname}`)
        if (kind === 'ai-pdf') refreshExports(wsId).catch(() => undefined)
      } catch (e) {
        onShowToast(e instanceof Error ? e.message : 'Export error')
      } finally {
        setExportingKind(null)
      }
      return
    }
    window.open(url, '_blank')
  }

  async function handleArchiveSource(url: string, title: string) {
    if (!wsId || !url) return
    setArchivingUrl(url)
    try {
      const res = await api.archiveWorkspaceEvidence(wsId, url, title)
      await refreshEvidence(wsId)
      onShowToast(
        vi
          ? `Đã lưu chứng cứ SHA-256: ${res.snapshot.sha256_short}`
          : `Archived SHA-256: ${res.snapshot.sha256_short}`,
      )
    } catch (err) {
      onShowToast(err instanceof Error ? err.message : vi ? 'Không lưu được URL công khai' : 'Archive failed')
    } finally {
      setArchivingUrl(null)
    }
  }

  async function handleManualRefresh() {
    setRefreshing(true)
    try {
      await Promise.all([
        onRefreshNow(),
        refreshExports(wsId),
        refreshCrossLinks(wsId),
        refreshEvidence(wsId),
        refreshHypotheses(wsId),
        refreshGraphIntelligence(wsId, graphScope),
        graphScope === 'global' ? refreshGlobalGraph() : Promise.resolve(),
      ])
      onShowToast(vi ? 'Đã cập nhật dữ liệu mới nhất' : 'Workspace refreshed')
    } finally {
      setRefreshing(false)
    }
  }

  async function handleFindShortestPath(e: React.FormEvent) {
    e.preventDefault()
    if (!pathSource.trim() || !pathTarget.trim()) return
    setFindingPath(true)
    try {
      const res = await api.findShortestPath(pathSource.trim(), pathTarget.trim(), 5, 5)
      setPathResult(res)
      setActivePathIdx(0)
      if (res.ok && res.path_count > 0) {
        const firstPath = res.paths[0]
        const spansMultiple = new Set(
          firstPath.steps.flatMap((s) => s.workspace_ids || []),
        ).size > 1
        if (spansMultiple || graphScope === 'global') {
          if (!globalGraph) await refreshGlobalGraph()
          setGraphScope('global')
        }
        onShowToast(vi ? `Tìm thấy ${res.path_count} chuỗi nối (${firstPath.hops} chặng)` : `Found ${res.path_count} path(s)`)
      } else {
        onShowToast(vi ? 'Chưa tìm thấy đường nối trực tiếp giữa hai thực thể' : 'No path found')
      }
    } catch (err) {
      onShowToast(err instanceof Error ? err.message : 'Path search error')
    } finally {
      setFindingPath(false)
    }
  }

  async function handleMergeSelectedNode() {
    if (!wsId || !selectedNode || !mergeTargetId) return
    setMergingNode(true)
    try {
      await api.mergeNodes(wsId, selectedNode.id, [mergeTargetId])
      setMergeTargetId('')
      await onRefreshNow()
      onShowToast(vi ? `Đã gộp thực thể trùng vào "${selectedNode.label}"` : 'Merged duplicate entity')
    } catch (err) {
      onShowToast(err instanceof Error ? err.message : 'Merge failed')
    } finally {
      setMergingNode(false)
    }
  }

  async function handleAddHypothesis(e: React.FormEvent) {
    e.preventDefault()
    if (!wsId || !newHypoStmt.trim()) return
    setSavingHypo(true)
    try {
      await api.upsertHypothesis(wsId, {
        statement: newHypoStmt.trim(),
        status: newHypoStatus,
        confidence: newHypoStatus === 'SUPPORTED' ? 0.8 : newHypoStatus === 'REFUTED' ? 0.15 : 0.5,
      })
      setNewHypoStmt('')
      setNewHypoOpen(false)
      await refreshHypotheses(wsId)
      onShowToast(vi ? 'Đã thêm giả thuyết ACH' : 'Added ACH hypothesis')
    } catch (err) {
      onShowToast(err instanceof Error ? err.message : 'Save hypothesis failed')
    } finally {
      setSavingHypo(false)
    }
  }

  async function handleDeleteHypothesis(hid: string) {
    try {
      await api.deleteHypothesis(hid)
      await refreshHypotheses(wsId)
      onShowToast(vi ? 'Đã xóa giả thuyết' : 'Deleted hypothesis')
    } catch (err) {
      onShowToast(err instanceof Error ? err.message : 'Delete failed')
    }
  }

  async function handleSearchRag(e: React.FormEvent) {
    e.preventDefault()
    if (ragQuery.trim().length < 2) return
    setRagSearching(true)
    setRagSearched(true)
    try {
      const res = await api.searchEvidenceVault(ragQuery.trim(), 10)
      setRagHits(res.hits || [])
    } catch (err) {
      onShowToast(err instanceof Error ? err.message : 'Search failed')
    } finally {
      setRagSearching(false)
    }
  }

  async function openSourcesModal() {
    if (!wsId) return
    setSourcesModalOpen(true)
    setSourceTierFilter('ALL')
    setLoadingSources(true)
    try {
      const res = await api.auditWorkspaceSources(wsId, false)
      setAuditedSources(res.sources || [])
    } catch (err) {
      onShowToast(err instanceof Error ? err.message : 'Failed to load sources')
    } finally {
      setLoadingSources(false)
    }
  }

  async function handleCheckLiveSources() {
    if (!wsId) return
    setCheckingLiveSources(true)
    try {
      const res = await api.auditWorkspaceSources(wsId, true)
      setAuditedSources(res.sources || [])
      const deadCnt = res.counts_by_health?.dead || 0
      const blkCnt = res.counts_by_health?.bot_blocked || 0
      onShowToast(
        vi
          ? `Đã kiểm tra ${res.total} nguồn: ${res.counts_by_health?.alive || 0} sống · ${blkCnt} chặn bot · ${deadCnt} hỏng`
          : `Checked ${res.total} URLs: ${res.counts_by_health?.alive || 0} alive · ${blkCnt} bot-blocked · ${deadCnt} dead`,
      )
    } catch (err) {
      onShowToast(err instanceof Error ? err.message : 'Live audit failed')
    } finally {
      setCheckingLiveSources(false)
    }
  }

  async function handlePruneSources(urls: string[]) {
    if (!wsId || urls.length === 0) return
    setPruningSources(true)
    try {
      const res = await api.pruneWorkspaceSources(wsId, urls)
      onShowToast(vi ? `Đã gỡ ${res.removed_refs} liên kết hỏng/rác` : `Removed ${res.removed_refs} URL reference(s)`)
      const [auditRes] = await Promise.all([api.auditWorkspaceSources(wsId, false), onRefreshNow()])
      setAuditedSources(auditRes.sources || [])
    } catch (err) {
      onShowToast(err instanceof Error ? err.message : 'Prune failed')
    } finally {
      setPruningSources(false)
    }
  }

  const filteredAuditedSources = useMemo(() => {
    return auditedSources.filter((s) => {
      if (sourceTierFilter === 'ALL') return true
      if (sourceTierFilter === 'official') return s.tier === 'official'
      if (sourceTierFilter === 'press') return s.tier === 'press' || s.tier === 'general'
      if (sourceTierFilter === 'aggregator') return s.tier === 'aggregator' || s.tier === 'junk'
      if (sourceTierFilter === 'problem') {
        return s.tier === 'junk' || s.live_status === 'dead' || s.live_status === 'bot_blocked'
      }
      return true
    })
  }, [auditedSources, sourceTierFilter])

  const badSourceUrls = useMemo(
    () => auditedSources.filter((s) => s.tier === 'junk' || s.live_status === 'dead').map((s) => s.url),
    [auditedSources],
  )

  async function handleAddHumanDossier(e: React.FormEvent) {
    e.preventDefault()
    if (!wsId || !newKey.trim() || !newVal.trim()) return
    setSavingNew(true)
    try {
      const prefix = newPrefix ? `${newPrefix} ` : ''
      const valWithTag =
        detectEpistemicTag(newVal) === 'NONE' && prefix ? `${prefix}${newVal.trim()}` : newVal.trim()
      await api.addDossier(wsId, {
        field_key: newKey.trim(),
        field_value: valWithTag,
        source_url: newUrl.trim(),
        subject_name: newSubject.trim(),
        subject_relation: newRelation.trim(),
      })
      setNewKey('')
      setNewVal('')
      setNewUrl('')
      setNewSubject('')
      setNewRelation('')
      setAddFormOpen(false)
      await onRefreshNow()
      onShowToast(vi ? 'Đã thêm ghi chú vào hồ sơ' : 'Saved note to dossier')
    } catch (err) {
      onShowToast(err instanceof Error ? err.message : 'Save error')
    } finally {
      setSavingNew(false)
    }
  }

  async function handleSaveInlineEdit(id: string) {
    if (!editKey.trim() || !editVal.trim()) return
    try {
      await api.updateDossier(id, { field_key: editKey.trim(), field_value: editVal.trim() })
      setEditingId(null)
      await onRefreshNow()
      onShowToast(vi ? 'Đã lưu thay đổi' : 'Saved changes')
    } catch (err) {
      onShowToast(err instanceof Error ? err.message : 'Update error')
    }
  }

  async function handleDeleteDossierItem(id: string) {
    try {
      await api.deleteDossier(id)
      await onRefreshNow()
      onShowToast(vi ? 'Đã xóa mục này' : 'Removed item')
    } catch (err) {
      onShowToast(err instanceof Error ? err.message : 'Delete error')
    }
  }

  async function handleDeleteNode(nodeId: string) {
    try {
      await api.deleteGraphNode(nodeId)
      setConfirmDeleteNodeId(null)
      if (selectedNodeId === nodeId) setSelectedNodeId(null)
      await onRefreshNow()
      onShowToast(vi ? 'Đã xóa thực thể' : 'Removed entity')
    } catch (err) {
      onShowToast(err instanceof Error ? err.message : 'Delete error')
    }
  }

  async function handleDeleteEdge(edgeId: string) {
    try {
      await api.deleteGraphEdge(edgeId)
      setConfirmDeleteEdgeId(null)
      if (selectedEdgeId === edgeId) setSelectedEdgeId(null)
      await Promise.all([onRefreshNow(), refreshGraphIntelligence(wsId, graphScope)])
      onShowToast(vi ? 'Đã xóa liên kết' : 'Removed link')
    } catch (err) {
      onShowToast(err instanceof Error ? err.message : 'Delete error')
    }
  }

  async function handleUpdateEdgeStatus(edge: GraphEdgeItem, nextStatus: 'VERIFIED' | 'HYPOTHESIS' | 'REJECTED') {
    if (!edge?.id) return
    setVerifyingEdgeId(edge.id)
    try {
      const nextConf = nextStatus === 'VERIFIED' ? Math.max(0.85, edge.confidence || 0.7) : edge.confidence
      await api.patchGraphEdge(edge.id, { status: nextStatus, confidence: nextConf })
      await Promise.all([onRefreshNow(), refreshGraphIntelligence(wsId, graphScope)])
      onShowToast(
        nextStatus === 'VERIFIED'
          ? vi
            ? 'Đã duyệt liên kết -> VERIFIED'
            : 'Verified graph link'
          : vi
            ? `Đã chuyển trạng thái -> ${nextStatus}`
            : `Updated link -> ${nextStatus}`,
      )
    } catch (err) {
      onShowToast(err instanceof Error ? err.message : vi ? 'Cập nhật liên kết thất bại' : 'Update failed')
    } finally {
      setVerifyingEdgeId(null)
    }
  }

  async function handleCreateHypothesisFromPrediction(pred: PredictedHiddenLink) {
    if (!wsId) return
    setCreatingHypothesisKey(pred.pair_key)
    try {
      const created = await api.createGraphEdge(wsId, {
        source_id: pred.source_id,
        target_id: pred.target_id,
        relation: 'POSSIBLE_LINK',
        confidence: pred.predicted_probability || 0.45,
        status: 'HYPOTHESIS',
        evidence_quote: `Adamic-Adar (${pred.adamic_adar_score}) qua ${(pred.shared_bridges || []).slice(0, 3).join(', ')}`,
      })
      setSelectedPrediction(null)
      setSelectedEdgeId(created.id)
      await Promise.all([onRefreshNow(), refreshGraphIntelligence(wsId, graphScope)])
      onShowToast(vi ? 'Đã lưu giả thuyết liên kết lên đồ thị' : 'Saved predicted link as HYPOTHESIS')
    } catch (err) {
      onShowToast(err instanceof Error ? err.message : vi ? 'Không tạo được giả thuyết' : 'Create hypothesis failed')
    } finally {
      setCreatingHypothesisKey(null)
    }
  }

  function handleCopyGraphIntelMcpPrompt() {
    if (!wsId) return
    const topPreds = (graphIntel?.predicted_hidden_links || []).slice(0, 3)
    const topUnverified = (graphIntel?.unverified_edges || []).slice(0, 3)
    const lines = [
      `Mục tiêu: Phân tích & mở rộng Đồ thị 8 chiều cho chuyên án "${workspace?.name || wsId}" (workspace_id: ${wsId}) bằng hệ thống MCP Dupin.`,
      `1. Gọi \`dupin_graph_intelligence(workspace_id="${wsId}", scope="${graphScope}", top_k_links=10)\` để đọc các liên kết ẩn Adamic-Adar, các cạnh HYPOTHESIS chưa kiểm chứng và nút cầu nối.`,
      ...(topPreds.length > 0
        ? [
            `2. Ưu tiên điều tra liên kết ẩn đề xuất:`,
            ...topPreds.map(
              (p, i) =>
                `   - [${i + 1}] "${p.source_label}" <-> "${p.target_label}" (xác suất ${Math.round(p.predicted_probability * 100)}%, cầu nối: ${(p.shared_bridges || []).join(', ')}). Query gợi ý: ${p.suggested_search_queries[0] || ''}`,
            ),
          ]
        : []),
      ...(topUnverified.length > 0
        ? [
            `3. Kiểm chứng các cạnh đang là HYPOTHESIS bằng \`dupin_search_web\` / \`dupin_batch_pipeline\` rồi gọi \`dupin_verify_graph_edge(edge_id, status="VERIFIED", evidence_quote, source_url)\`:`,
            ...topUnverified.map((u) => `   - edge_id="${u.edge_id}": ${u.source_label} --[${u.relation}]--> ${u.target_label}`),
          ]
        : []),
      `4. Sau khi xác thực nguồn gốc công khai, gọi \`dupin_upsert_graph_batch\` + \`dupin_save_dossier\` + \`dupin_sync_chat_turn\` để cập nhật lại UI.`,
    ]
    copyText(lines.join('\n'), vi ? 'Đã copy lệnh MCP Đồ thị cho AI Agent' : 'Copied Graph MCP instructions')
  }

  function handleCopyPredictionMcpPrompt(pred: PredictedHiddenLink) {
    if (!wsId) return
    const q1 = pred.suggested_search_queries?.[0] || `"${pred.source_label}" "${pred.target_label}"`
    const prompt = [
      `Nhiệm vụ MCP Dupin (Chuyên án workspace_id="${wsId}"):`,
      `Kiểm tra giả thuyết liên kết ẩn giữa "${pred.source_label}" và "${pred.target_label}" (Adamic-Adar: ${pred.adamic_adar_score}, xác suất thuật toán ${Math.round(pred.predicted_probability * 100)}%, cầu nối chung: ${(pred.shared_bridges || []).join(', ') || 'không rõ'}).`,
      `1. Chạy \`dupin_batch_pipeline\` với queries: ${JSON.stringify(pred.suggested_search_queries?.length ? pred.suggested_search_queries : [q1])}`,
      `2. Nếu có nguồn công khai xác nhận quan hệ (hoặc bác bỏ), gọi \`dupin_upsert_graph_batch(workspace_id="${wsId}", ...)\` với \`status="VERIFIED"\`, \`evidence_quote\` nguyên văn và \`source_url\` chuẩn.`,
      `3. Đồng bộ kết quả lên Hồ sơ & Chat bằng \`dupin_save_dossier\` và \`dupin_sync_chat_turn\`.`,
    ].join('\n')
    copyText(prompt, vi ? 'Đã copy lệnh MCP điều tra liên kết ẩn' : 'Copied hidden-link MCP prompt')
  }

  function handleCopyEdgeMcpPrompt(edge: GraphEdgeItem) {
    if (!wsId) return
    const srcLabel = displayedNodeMap.get(edge.source_id)?.label || edge.source_id
    const tgtLabel = displayedNodeMap.get(edge.target_id)?.label || edge.target_id
    const prompt = [
      `Nhiệm vụ MCP Dupin (Chuyên án workspace_id="${wsId}"):`,
      `Kiểm chứng quan hệ đồ thị: "${srcLabel}" --[${edge.relation}]--> "${tgtLabel}" (edge_id="${edge.id}", trạng thái hiện tại: ${edge.status}).`,
      `1. Gọi \`dupin_search_web(query='"${srcLabel}" "${tgtLabel}"')\`, nếu có file/trang liên quan thì đọc kỹ bằng \`dupin_read_doc_cached\` / \`dupin_fetch_page_structured\`.`,
      `2. Nếu xác nhận đúng sự thật: gọi \`dupin_verify_graph_edge(edge_id="${edge.id}", status="VERIFIED", confidence=0.9, evidence_quote="...", source_url="...")\`.`,
      `3. Nếu có bằng chứng bác bỏ: gọi \`dupin_verify_graph_edge(edge_id="${edge.id}", status="REJECTED", ...)\`.`,
    ].join('\n')
    copyText(prompt, vi ? 'Đã copy lệnh MCP kiểm chứng cạnh' : 'Copied edge verify MCP prompt')
  }

  function handleCopyNodeMcpPrompt(node: GraphNodeItem) {
    if (!wsId) return
    const prompt = [
      `Nhiệm vụ MCP Dupin (Chuyên án workspace_id="${wsId}"):`,
      `Mở rộng thông tin & liên kết sâu cho thực thể "${node.label}" (loại: ${node.type}).`,
      `1. Gọi \`dupin_graph_intelligence(workspace_id="${wsId}", scope="${graphScope}")\` để xem các thực thể có thể nối tới "${node.label}".`,
      `2. Dùng \`dupin_batch_pipeline\` tìm văn bản chính thức/cổng thông tin công khai về "${node.label}" và trích xuất thêm tổ chức, chức vụ, địa điểm, dự án liên quan.`,
      `3. Ghi nhận bằng \`dupin_upsert_graph_batch\` và \`dupin_save_dossier\`.`,
    ].join('\n')
    copyText(prompt, vi ? `Đã copy lệnh MCP mở rộng "${node.label}"` : 'Copied node expand MCP prompt')
  }

  function renderGraphInspectorPanel() {
    if (selectedPrediction) {
      const pct = Math.round((selectedPrediction.predicted_probability || 0) * 100)
      return (
        <div className="space-y-3 p-4">
          <div className="flex items-start justify-between gap-2 border-b pb-3" style={{ borderColor: 'var(--color-hairline)' }}>
            <div className="min-w-0">
              <span
                className="inline-flex items-center gap-1 px-2 py-0.5 text-[10.5px] font-semibold"
                style={{ background: 'var(--tint-purple-bg)', color: 'var(--tint-purple-fg)', borderRadius: 'var(--radius-xs)' }}
              >
                <Sparkles className="h-3 w-3" />
                <span>{vi ? `DỰ ĐOÁN ADAMIC-ADAR · ${pct}%` : `PREDICTED LINK · ${pct}%`}</span>
              </span>
              <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[13.5px] font-semibold" style={{ color: 'var(--color-ink)' }}>
                <button
                  type="button"
                  onClick={() => handleSelectNodeClean(selectedPrediction.source_id)}
                  className="text-left hover:underline"
                >
                  {selectedPrediction.source_label}
                </button>
                <span style={{ color: 'var(--tint-purple-fg)' }}>⟷</span>
                <button
                  type="button"
                  onClick={() => handleSelectNodeClean(selectedPrediction.target_id)}
                  className="text-left hover:underline"
                >
                  {selectedPrediction.target_label}
                </button>
              </div>
              <div className="mt-1 font-mono text-[10.5px]" style={{ color: 'var(--color-muted)' }}>
                Adamic-Adar score: {selectedPrediction.adamic_adar_score} · {selectedPrediction.shared_bridges?.length || 0}{' '}
                {vi ? 'cầu nối chung' : 'shared bridges'}
              </div>
            </div>
            <button
              type="button"
              onClick={() => setSelectedPrediction(null)}
              className="p-1"
              style={{ color: 'var(--color-muted)' }}
              title={vi ? 'Đóng' : 'Close'}
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>

          {selectedPrediction.shared_bridges && selectedPrediction.shared_bridges.length > 0 && (
            <div>
              <div className="mb-1.5 text-[11px] font-medium" style={{ color: 'var(--color-muted)' }}>
                {vi ? 'Thực thể cầu nối trung gian' : 'Shared bridge entities'}
              </div>
              <div className="flex flex-wrap gap-1.5">
                {selectedPrediction.shared_bridges.map((bridgeLabel, bIdx) => {
                  const matchedNode = displayedNodes.find(
                    (nd) => nd.label.toLowerCase() === bridgeLabel.toLowerCase(),
                  )
                  return (
                    <button
                      key={`${bridgeLabel}-${bIdx}`}
                      type="button"
                      onClick={() => matchedNode && handleSelectNodeClean(matchedNode.id)}
                      className="btn-secondary h-6 px-2 text-[10.5px]"
                    >
                      {bridgeLabel}
                    </button>
                  )
                })}
              </div>
            </div>
          )}

          {selectedPrediction.suggested_search_queries.length > 0 && (
            <div>
              <div className="mb-1.5 text-[11px] font-medium" style={{ color: 'var(--color-muted)' }}>
                {vi ? 'Truy vấn tìm kiếm gợi ý cho Agent' : 'Suggested search queries'}
              </div>
              <div className="space-y-1">
                {selectedPrediction.suggested_search_queries.map((q, idx) => (
                  <button
                    key={idx}
                    type="button"
                    onClick={() => copyText(q, vi ? 'Đã copy truy vấn tìm kiếm' : 'Copied search query')}
                    className="flex w-full items-center justify-between gap-2 border px-2.5 py-1.5 text-left font-mono text-[10.5px] transition-colors hover:opacity-90"
                    style={{
                      background: 'var(--color-canvas-soft)',
                      borderColor: 'var(--color-hairline)',
                      color: 'var(--color-body)',
                      borderRadius: 'var(--radius-sm)',
                    }}
                  >
                    <span className="truncate">{q}</span>
                    <ClipboardCopy className="h-3 w-3 shrink-0" style={{ color: 'var(--color-muted)' }} />
                  </button>
                ))}
              </div>
            </div>
          )}

          <div className="flex flex-wrap items-center gap-2 pt-1">
            <button
              type="button"
              onClick={() => handleCopyPredictionMcpPrompt(selectedPrediction)}
              className="btn-primary h-7.5 px-3 text-[11.5px]"
            >
              <ClipboardCopy className="h-3.5 w-3.5" />
              <span>{vi ? 'Copy lệnh MCP điều tra' : 'Copy MCP prompt'}</span>
            </button>
            {graphScope === 'workspace' && wsId && (
              <button
                type="button"
                disabled={creatingHypothesisKey === selectedPrediction.pair_key}
                onClick={() => handleCreateHypothesisFromPrediction(selectedPrediction)}
                className="btn-secondary h-7.5 px-2.5 text-[11.5px] disabled:opacity-45"
              >
                <Plus className="h-3.5 w-3.5" />
                <span>
                  {creatingHypothesisKey === selectedPrediction.pair_key
                    ? '...'
                    : vi
                      ? 'Lưu làm Giả thuyết'
                      : 'Save Hypothesis'}
                </span>
              </button>
            )}
          </div>
        </div>
      )
    }

    if (selectedEdge) {
      const srcNode = displayedNodeMap.get(selectedEdge.source_id)
      const tgtNode = displayedNodeMap.get(selectedEdge.target_id)
      const st = (selectedEdge.status || 'VERIFIED').toUpperCase()
      const badgeStyle =
        st === 'VERIFIED'
          ? { bg: 'var(--tint-success-bg)', fg: 'var(--tint-success-fg)' }
          : st === 'REJECTED'
            ? { bg: 'var(--tint-error-bg)', fg: 'var(--tint-error-fg)' }
            : { bg: 'var(--tint-warn-bg)', fg: 'var(--tint-warn-fg)' }
      const ext = safeExternalUrl(selectedEdge.source_url)
      const snap = ext ? evidenceByUrl.get(ext.replace(/\/+$/, '').toLowerCase()) : undefined

      return (
        <div className="space-y-3 p-4">
          <div className="flex items-start justify-between gap-2 border-b pb-3" style={{ borderColor: 'var(--color-hairline)' }}>
            <div className="min-w-0">
              <span
                className="inline-flex items-center gap-1 px-2 py-0.5 text-[10.5px] font-semibold"
                style={{ background: badgeStyle.bg, color: badgeStyle.fg, borderRadius: 'var(--radius-xs)' }}
              >
                <ShieldCheck className="h-3 w-3" />
                <span>
                  {st} · {Math.round((selectedEdge.confidence || 0) * 100)}%
                </span>
              </span>
              <div className="mt-2 space-y-1 text-[13px] font-semibold" style={{ color: 'var(--color-ink)' }}>
                <button type="button" onClick={() => handleSelectNodeClean(selectedEdge.source_id)} className="block text-left hover:underline">
                  {srcNode?.label || selectedEdge.source_id}
                </button>
                <div className="inline-flex items-center gap-1 font-mono text-[11px]" style={{ color: 'var(--color-primary)' }}>
                  <ArrowRight className="h-3 w-3" />
                  <span>{selectedEdge.relation}</span>
                </div>
                <button type="button" onClick={() => handleSelectNodeClean(selectedEdge.target_id)} className="block text-left hover:underline">
                  {tgtNode?.label || selectedEdge.target_id}
                </button>
              </div>
            </div>
            <div className="flex items-center gap-1">
              {confirmDeleteEdgeId === selectedEdge.id ? (
                <>
                  <button
                    type="button"
                    onClick={() => handleDeleteEdge(selectedEdge.id)}
                    className="btn-secondary h-7 px-2 text-[11px]"
                    style={{ background: 'var(--color-semantic-error)', color: 'var(--color-on-primary)', borderColor: 'transparent' }}
                  >
                    {vi ? 'Xóa' : 'Delete'}
                  </button>
                  <button type="button" onClick={() => setConfirmDeleteEdgeId(null)} className="px-1.5 py-0.5 text-[11px]" style={{ color: 'var(--color-muted)' }}>
                    {vi ? 'Hủy' : 'Cancel'}
                  </button>
                </>
              ) : (
                <button
                  type="button"
                  onClick={() => setConfirmDeleteEdgeId(selectedEdge.id)}
                  className="p-1"
                  style={{ color: 'var(--color-muted)' }}
                  title={vi ? 'Xóa liên kết này' : 'Delete edge'}
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              )}
              <button type="button" onClick={() => setSelectedEdgeId(null)} className="p-1" style={{ color: 'var(--color-muted)' }}>
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>

          {selectedEdge.evidence_quote && (
            <div
              className="border p-2.5 text-[12px] leading-relaxed"
              style={{
                background: 'var(--color-canvas-soft)',
                borderColor: 'var(--color-hairline)',
                borderRadius: 'var(--radius-sm)',
                color: 'var(--color-body)',
              }}
            >
              “{selectedEdge.evidence_quote}”
            </div>
          )}

          {ext && (
            <div className="flex flex-wrap items-center gap-2 text-[11px]">
              <a
                href={ext}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 font-mono hover:underline"
                style={{ color: 'var(--color-primary)' }}
              >
                <span>{formatHostname(ext)}</span>
                <ExternalLink className="h-3 w-3" />
              </a>
              {snap ? (
                <a
                  href={snap.view_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 px-1.5 py-0.5 font-mono text-[10px]"
                  style={{ background: 'var(--tint-success-bg)', color: 'var(--tint-success-fg)', borderRadius: 'var(--radius-xs)' }}
                >
                  <Lock className="h-2.5 w-2.5" />
                  <span>SHA-256: {snap.sha256_short}</span>
                </a>
              ) : (
                wsId && (
                  <button
                    type="button"
                    disabled={archivingUrl === ext}
                    onClick={() => handleArchiveSource(ext, `${srcNode?.label || ''} -> ${tgtNode?.label || ''}`)}
                    className="btn-secondary h-6 px-2 text-[10.5px] disabled:opacity-45"
                  >
                    <Lock className="h-2.5 w-2.5" />
                    <span>{archivingUrl === ext ? '...' : vi ? 'Lưu bằng chứng' : 'Archive'}</span>
                  </button>
                )
              )}
            </div>
          )}

          <div className="flex flex-wrap items-center gap-2 pt-1">
            {st !== 'VERIFIED' ? (
              <button
                type="button"
                disabled={verifyingEdgeId === selectedEdge.id}
                onClick={() => handleUpdateEdgeStatus(selectedEdge, 'VERIFIED')}
                className="btn-primary h-7.5 px-3 text-[11.5px] disabled:opacity-45"
              >
                <CheckCircle2 className="h-3.5 w-3.5" />
                <span>{verifyingEdgeId === selectedEdge.id ? '...' : vi ? 'Duyệt VERIFIED' : 'Approve VERIFIED'}</span>
              </button>
            ) : (
              <button
                type="button"
                disabled={verifyingEdgeId === selectedEdge.id}
                onClick={() => handleUpdateEdgeStatus(selectedEdge, 'HYPOTHESIS')}
                className="btn-secondary h-7.5 px-2.5 text-[11.5px] disabled:opacity-45"
              >
                <span>{vi ? 'Chuyển Giả thuyết' : 'Mark Hypothesis'}</span>
              </button>
            )}
            <button
              type="button"
              onClick={() => handleCopyEdgeMcpPrompt(selectedEdge)}
              className="btn-secondary h-7.5 px-2.5 text-[11.5px]"
            >
              <ClipboardCopy className="h-3.5 w-3.5" />
              <span>{vi ? 'Copy lệnh MCP' : 'Copy MCP'}</span>
            </button>
          </div>
        </div>
      )
    }

    if (selectedNode) {
      const nodeClusterId = graphIntel?.node_community_map?.[selectedNode.id]
      return (
        <div className="space-y-3 p-4">
          <div className="border-b pb-3" style={{ borderColor: 'var(--color-hairline)' }}>
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span
                    className="inline-block px-2 py-0.5 text-[10.5px] font-medium"
                    style={{
                      background: nodeTypePillStyle(selectedNode.type).bg,
                      color: nodeTypePillStyle(selectedNode.type).fg,
                      borderRadius: 'var(--radius-xs)',
                    }}
                  >
                    {nodeTypeLabel(selectedNode.type, vi)} · {Math.round(selectedNode.confidence * 100)}%
                  </span>
                  {nodeClusterId !== undefined && (
                    <span
                      className="inline-block px-1.5 py-0.5 font-mono text-[10px] font-medium"
                      style={{ background: 'var(--tint-primary-bg)', color: 'var(--tint-primary-fg)', borderRadius: 'var(--radius-xs)' }}
                    >
                      {vi ? `Cụm #${nodeClusterId}` : `Cluster #${nodeClusterId}`}
                    </span>
                  )}
                </div>
                <h4 className="mt-1.5 text-[14px] font-semibold" style={{ color: 'var(--color-ink)' }}>
                  {selectedNode.label}
                </h4>
              </div>
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  onClick={() => handleCopyNodeMcpPrompt(selectedNode)}
                  className="btn-secondary h-7 px-2 text-[10.5px]"
                  title={vi ? 'Copy lệnh MCP mở rộng thực thể này' : 'Copy MCP prompt to expand node'}
                >
                  <ClipboardCopy className="h-3 w-3" />
                  <span>MCP</span>
                </button>
                {confirmDeleteNodeId === selectedNode.id ? (
                  <>
                    <button
                      onClick={() => handleDeleteNode(selectedNode.id)}
                      className="px-2 py-0.5 text-[11px] font-medium"
                      style={{
                        background: 'var(--color-semantic-error)',
                        color: 'var(--color-on-primary)',
                        borderRadius: 'var(--radius-xs)',
                      }}
                    >
                      {vi ? 'Xóa' : 'Delete'}
                    </button>
                    <button onClick={() => setConfirmDeleteNodeId(null)} className="px-1.5 py-0.5 text-[11px]" style={{ color: 'var(--color-muted)' }}>
                      {vi ? 'Hủy' : 'Cancel'}
                    </button>
                  </>
                ) : (
                  <>
                    <button
                      onClick={() => setConfirmDeleteNodeId(selectedNode.id)}
                      className="p-1"
                      style={{ color: 'var(--color-muted)' }}
                      title={vi ? 'Xóa thực thể này' : 'Delete entity'}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                    <button onClick={() => setSelectedNodeId(null)} className="p-1" style={{ color: 'var(--color-muted)' }}>
                      <X className="h-3.5 w-3.5" />
                    </button>
                  </>
                )}
              </div>
            </div>

            {selectedNode.claims.length > 0 && (
              <div className="mt-2 space-y-1">
                {selectedNode.claims.slice(0, 6).map((c, idx) => (
                  <div key={idx} className="text-[12px]" style={{ color: 'var(--color-body)' }}>
                    <span className="font-mono font-medium">{c.key}:</span> {String(c.value)}
                  </div>
                ))}
              </div>
            )}

            {graphScope === 'workspace' && wsId && nodes.length > 1 && (
              <div
                className="mt-2.5 flex items-center gap-1.5 border-t pt-2.5"
                style={{ borderColor: 'var(--color-hairline)' }}
              >
                <GitMerge className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--color-muted)' }} />
                <select
                  value={mergeTargetId}
                  onChange={(e) => setMergeTargetId(e.target.value)}
                  className="min-w-0 flex-1 border px-2 py-1 text-[11px] outline-none"
                  style={{
                    background: 'var(--color-canvas)',
                    borderColor: 'var(--color-hairline)',
                    borderRadius: 'var(--radius-xs)',
                    color: 'var(--color-ink)',
                  }}
                >
                  <option value="">{vi ? 'Chọn thực thể trùng để gộp vào...' : 'Merge duplicate into this...'}</option>
                  {nodes
                    .filter((other) => other.id !== selectedNode.id)
                    .map((other) => (
                      <option key={other.id} value={other.id}>
                        {other.label} ({nodeTypeLabel(other.type, vi)})
                      </option>
                    ))}
                </select>
                <button
                  type="button"
                  onClick={handleMergeSelectedNode}
                  disabled={!mergeTargetId || mergingNode}
                  className="btn-secondary h-7 px-2 text-[11px] disabled:opacity-40"
                >
                  {mergingNode ? '...' : vi ? 'Gộp' : 'Merge'}
                </button>
              </div>
            )}
          </div>

          <div className="divide-y" style={{ borderColor: 'var(--color-hairline)' }}>
            <div className="pb-1.5 text-[11px] font-medium" style={{ color: 'var(--color-muted)' }}>
              {vi ? `Liên kết trực tiếp (${selectedNodeEdges.length})` : `Connected links (${selectedNodeEdges.length})`}
            </div>
            {selectedNodeEdges.map(({ edge, other, dir }) => {
              const ext = safeExternalUrl(edge.source_url)
              return (
                <div key={edge.id} className="py-2.5 text-[12px]" style={{ borderColor: 'var(--color-hairline)' }}>
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => handleSelectEdgeClean(edge.id)}
                          className="font-mono text-[10.5px] hover:underline"
                          style={{ color: 'var(--color-primary)' }}
                        >
                          {dir === 'out' ? `-> ${edge.relation}` : `<- ${edge.relation}`}
                        </button>
                        {edge.status !== 'VERIFIED' && (
                          <span
                            className="px-1 py-0.5 text-[9.5px] font-medium"
                            style={{ background: 'var(--tint-warn-bg)', color: 'var(--tint-warn-fg)', borderRadius: 'var(--radius-xs)' }}
                          >
                            {edge.status}
                          </span>
                        )}
                      </div>
                      <button
                        onClick={() => other && handleSelectNodeClean(other.id)}
                        className="mt-0.5 block truncate text-left font-medium hover:underline"
                        style={{ color: 'var(--color-ink)' }}
                      >
                        {other?.label || '?'}
                      </button>
                    </div>
                    {confirmDeleteEdgeId === edge.id ? (
                      <button
                        onClick={() => handleDeleteEdge(edge.id)}
                        className="px-1.5 py-0.5 text-[10px]"
                        style={{
                          background: 'var(--color-semantic-error)',
                          color: 'var(--color-on-primary)',
                          borderRadius: 'var(--radius-xs)',
                        }}
                      >
                        {vi ? 'Xóa' : 'Delete'}
                      </button>
                    ) : (
                      <button onClick={() => setConfirmDeleteEdgeId(edge.id)} className="p-0.5" style={{ color: 'var(--color-muted)' }}>
                        <Trash2 className="h-3 w-3" />
                      </button>
                    )}
                  </div>
                  {edge.evidence_quote && (
                    <div className="mt-1 text-[11px] leading-snug" style={{ color: 'var(--color-body)' }}>
                      "{edge.evidence_quote}"
                    </div>
                  )}
                  {ext && (
                    <a
                      href={ext}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="mt-1 inline-flex items-center gap-1 font-mono text-[10px] hover:underline"
                      style={{ color: 'var(--color-muted)' }}
                    >
                      <span>{formatHostname(ext)}</span>
                      <ExternalLink className="h-2.5 w-2.5" />
                    </a>
                  )}
                </div>
              )
            })}
          </div>
        </div>
      )
    }

    const topPred = showPredictions ? graphIntel?.predicted_hidden_links?.[0] : undefined
    return (
      <div className="divide-y" style={{ borderColor: 'var(--color-hairline)' }}>
        {topPred && (
          <div
            className="flex items-center justify-between gap-2 px-4 py-2.5"
            style={{ background: 'var(--tint-purple-bg)', borderColor: 'var(--color-hairline)' }}
          >
            <button
              type="button"
              onClick={() => handleSelectPredictionClean(topPred)}
              className="min-w-0 flex-1 text-left"
            >
              <div className="flex items-center gap-1 text-[10.5px] font-semibold" style={{ color: 'var(--tint-purple-fg)' }}>
                <Sparkles className="h-3 w-3 shrink-0" />
                <span>
                  {vi ? `Gợi ý nối ẩn (${Math.round(topPred.predicted_probability * 100)}%)` : `Top predicted link`}
                </span>
              </div>
              <div className="truncate text-[12px] font-medium" style={{ color: 'var(--color-ink)' }}>
                {topPred.source_label} ⟷ {topPred.target_label}
              </div>
            </button>
            <button
              type="button"
              onClick={() => {
                setStudioTab('predictions')
                setFullGraphOpen(true)
              }}
              className="btn-secondary h-7 px-2 text-[10.5px]"
            >
              {vi ? `Xem ${graphIntel?.predicted_hidden_links.length}` : 'View all'}
            </button>
          </div>
        )}
        {filteredNodes.length === 0 ? (
          <div className="py-10 text-center text-[12px]" style={{ color: 'var(--color-muted)' }}>
            {vi ? 'Không có thực thể phù hợp.' : 'No matching entities.'}
          </div>
        ) : (
          filteredNodes.map((n) => {
            const pill = nodeTypePillStyle(n.type)
            return (
              <button
                key={n.id}
                onClick={() => handleSelectNodeClean(n.id)}
                className="agy-menu-item flex w-full items-center justify-between gap-3 px-4 py-2.5 text-left"
                style={{ borderColor: 'var(--color-hairline)' }}
              >
                <span className="truncate text-[12.5px] font-medium" style={{ color: 'var(--color-ink)' }}>
                  {n.label}
                </span>
                <span className="flex shrink-0 items-center gap-2">
                  <span
                    className="px-1.5 py-0.5 text-[10px] font-medium"
                    style={{ background: pill.bg, color: pill.fg, borderRadius: 'var(--radius-xs)' }}
                  >
                    {nodeTypeLabel(n.type, vi)}
                  </span>
                  <span className="tabular-nums font-mono text-[10.5px]" style={{ color: 'var(--color-muted)' }}>
                    {degreeMap.get(n.id) || 0}
                  </span>
                </span>
              </button>
            )
          })
        )}
      </div>
    )
  }

  return (
    <div
      className="flex-1 overflow-y-auto px-4 py-4 sm:px-6 sm:py-5"
      onClick={() => {
        if (exportMenuOpen) setExportMenuOpen(false)
      }}
    >
      <div className="@container mx-auto flex w-full max-w-[1360px] flex-col gap-5">
        {/* 1. Luminous Case Hero Banner */}
        <section
          className="surface-elevated relative px-6 py-5"
          style={{
            background: 'var(--hero-bg)',
            borderRadius: 'var(--radius-xl)',
          }}
        >
          <div className="flex flex-col justify-between gap-3.5 @[860px]:flex-row @[860px]:items-center">
            <div className="flex min-w-0 items-start gap-4">
              <div
                className="grid h-12 w-12 shrink-0 place-items-center text-[16px] font-bold tracking-tight"
                style={{
                  background: 'var(--color-brand-gradient)',
                  color: 'var(--color-on-primary)',
                  borderRadius: 'var(--radius-lg)',
                  boxShadow: 'inset 0 1px 0 oklch(1 0 0 / 0.25), 0 6px 16px -4px oklch(0.50 0.19 264 / 0.36)',
                }}
              >
                {getMonogram(workspace?.name || 'Dupin')}
              </div>

              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2.5">
                  <h2 className="truncate text-[18.5px] font-semibold tracking-[-0.02em]" style={{ color: 'var(--color-ink)' }}>
                    {workspace?.name || (vi ? 'Hồ sơ điều tra' : 'Investigation')}
                  </h2>
                  <span
                    className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap px-2.5 py-0.5 text-[11px] font-medium"
                    style={{
                      background: isLiveRecent ? 'var(--tint-success-bg)' : 'var(--tint-primary-bg)',
                      color: isLiveRecent ? 'var(--tint-success-fg)' : 'var(--tint-primary-fg)',
                      borderRadius: 'var(--radius-pill)',
                    }}
                  >
                    <span
                      className="h-1.5 w-1.5 rounded-full"
                      style={{ background: isLiveRecent ? 'var(--color-semantic-success)' : 'var(--color-primary)' }}
                    />
                    <span>{isLiveRecent ? (vi ? 'MCP đang chạy' : 'MCP active') : vi ? 'MCP sẵn sàng' : 'MCP ready'}</span>
                  </span>
                </div>

                {/* Progress & Metadata Row */}
                <div className="mt-2.5 flex flex-wrap items-center gap-3.5 text-[12px]" style={{ color: 'var(--color-muted)' }}>
                  {wsId && (
                    <button
                      onClick={() => copyText(wsId, vi ? `Đã copy mã hồ sơ: ${wsId}` : `Copied ID: ${wsId}`)}
                      className="agy-menu-item inline-flex shrink-0 items-center gap-1 whitespace-nowrap border px-2 py-0.5 font-mono text-[11px]"
                      style={{
                        background: 'var(--color-surface-card)',
                        borderColor: 'var(--color-hairline)',
                        color: 'var(--color-body)',
                        borderRadius: 'var(--radius-xs)',
                      }}
                      title={vi ? `Copy toàn bộ ID (${wsId})` : `Copy full ID (${wsId})`}
                    >
                      <span>WS: {wsId.slice(0, 8)}</span>
                      <ClipboardCopy className="h-3 w-3" style={{ color: 'var(--color-muted)' }} />
                    </button>
                  )}

                  {dossierStats.total > 0 && (
                    <div className="flex items-center gap-2.5">
                      <div
                        className="h-2 w-28 overflow-hidden"
                        style={{ background: 'var(--color-canvas-soft)', borderRadius: 'var(--radius-pill)' }}
                      >
                        <div
                          className="h-full transition-all"
                          style={{
                            width: `${dossierStats.pct}%`,
                            background: 'linear-gradient(90deg, var(--color-semantic-success), var(--color-primary))',
                            borderRadius: 'var(--radius-pill)',
                          }}
                        />
                      </div>
                      <span className="tabular-nums font-medium" style={{ color: 'var(--color-body)' }}>
                        {dossierStats.fact}/{dossierStats.total} {vi ? 'đã xác nhận' : 'verified'} ({dossierStats.pct}%)
                      </span>
                    </div>
                  )}
                </div>
              </div>
            </div>

            {/* Right Action Cluster */}
            <div className="flex shrink-0 flex-wrap items-center gap-2 @[860px]:flex-nowrap">
              <button
                onClick={onToggleAutoSync}
                className="btn-secondary inline-flex h-8 items-center gap-1.5 px-2.5 text-[11.5px]"
                style={{
                  background: autoSync ? 'var(--color-surface-strong)' : 'var(--color-surface-card)',
                }}
              >
                <span>{vi ? (autoSync ? 'Tự đồng bộ: Bật' : 'Tự đồng bộ: Tắt') : autoSync ? 'Auto-sync: On' : 'Auto-sync: Off'}</span>
              </button>

              <button
                onClick={handleManualRefresh}
                disabled={refreshing || !wsId}
                className="btn-secondary grid h-8 w-8 place-items-center disabled:opacity-40"
                title={vi ? 'Tải lại dữ liệu' : 'Reload'}
              >
                <RefreshCw className={`h-3.5 w-3.5 ${refreshing ? 'animate-spin' : ''}`} />
              </button>

              <button
                onClick={handleCopyFollowupPrompt}
                disabled={!wsId}
                className="btn-secondary inline-flex h-8 items-center gap-1.5 px-3 text-[12px] disabled:opacity-40"
              >
                <ClipboardCopy className="h-3.5 w-3.5" style={{ color: 'var(--color-muted)' }} />
                <span>{vi ? 'Copy lệnh Agent' : 'Copy Agent prompt'}</span>
              </button>

              <button
                onClick={handleCopyMcpConfig}
                className="btn-secondary inline-flex h-8 items-center gap-1.5 px-2.5 text-[12px]"
                title={vi ? 'Copy cấu hình MCP' : 'Copy MCP config'}
              >
                <Plug className="h-3.5 w-3.5" style={{ color: 'var(--color-muted)' }} />
                <span className="hidden xl:inline">MCP</span>
              </button>

              {/* Unified Export Dropdown */}
              <div className="relative" onClick={(e) => e.stopPropagation()}>
                <button
                  onClick={() => setExportMenuOpen((o) => !o)}
                  disabled={!wsId || Boolean(exportingKind)}
                  className="btn-primary inline-flex h-8 items-center gap-1.5 px-3.5 text-[12px] disabled:opacity-50"
                >
                  {exportingKind ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Download className="h-3.5 w-3.5" />}
                  <span>{exportingKind ? (vi ? 'Đang xuất...' : 'Exporting...') : vi ? 'Xuất báo cáo' : 'Export'}</span>
                  <ChevronDown className="h-3.5 w-3.5 opacity-85" />
                </button>

                {exportMenuOpen && (
                  <div
                    className="surface-popover agy-dropdown-in absolute right-0 top-10 z-30 w-60 space-y-0.5 p-1.5"
                    style={{ borderRadius: 'var(--radius-lg)' }}
                  >
                    <button
                      onClick={() => triggerExport('ai-pdf')}
                      className="agy-menu-item flex w-full items-center justify-between px-2.5 py-2 text-left text-[12.5px] font-medium"
                      style={{ color: 'var(--color-ink)', borderRadius: 'var(--radius-sm)' }}
                    >
                      <span className="flex items-center gap-2">
                        <FileText className="h-3.5 w-3.5" style={{ color: 'var(--color-primary)' }} />
                        <span>{vi ? 'Xuất PDF mới (AI tổng hợp)' : 'Generate AI Case PDF'}</span>
                      </span>
                      <span className="font-mono text-[10px]" style={{ color: 'var(--color-muted)' }}>
                        .pdf
                      </span>
                    </button>

                    {latestMatchedPdf && (
                      <button
                        onClick={() => {
                          setExportMenuOpen(false)
                          setPreviewPdf(latestMatchedPdf)
                        }}
                        className="agy-menu-item flex w-full items-center justify-between px-2.5 py-2 text-left text-[12.5px]"
                        style={{ color: 'var(--color-ink)', borderRadius: 'var(--radius-sm)' }}
                      >
                        <span className="flex items-center gap-2">
                          <Eye className="h-3.5 w-3.5" style={{ color: 'var(--tint-success-fg)' }} />
                          <span>{vi ? 'Xem PDF đã lưu mới nhất' : 'View latest saved PDF'}</span>
                        </span>
                      </button>
                    )}

                    <div className="my-1 border-t" style={{ borderColor: 'var(--color-hairline)' }} />

                    {(
                      [
                        ['ai-html', vi ? 'Bản in HTML A4' : 'Printable HTML A4', '.html'],
                        ['ai-docx', vi ? 'Tài liệu Word' : 'Word Document', '.docx'],
                        ['xlsx', vi ? 'Bảng tính Excel' : 'Excel Workbook', '.xlsx'],
                        ['json', vi ? 'Dữ liệu JSON chuẩn hóa' : 'Structured JSON', '.json'],
                      ] as const
                    ).map(([kind, lbl, ext]) => (
                      <button
                        key={kind}
                        onClick={() => triggerExport(kind)}
                        className="agy-menu-item flex w-full items-center justify-between px-2.5 py-1.5 text-left text-[12px]"
                        style={{ color: 'var(--color-body)', borderRadius: 'var(--radius-sm)' }}
                      >
                        <span>{lbl}</span>
                        <span className="font-mono text-[10px]" style={{ color: 'var(--color-muted)' }}>
                          {ext}
                        </span>
                      </button>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </div>
        </section>

        {/* 2. 4 Elevated Metric Cards with Soft Tinted Medallions */}
        <section className="grid grid-cols-2 gap-4 @[780px]:grid-cols-4">
          <div className="surface-elevated p-4.5" style={{ borderRadius: 'var(--radius-lg)' }}>
            <div className="flex items-center justify-between gap-2">
              <div className="text-[12.5px] font-medium" style={{ color: 'var(--color-muted)' }}>
                {vi ? 'Dữ kiện hồ sơ' : 'Recorded findings'}
              </div>
              <div
                className="grid h-8 w-8 shrink-0 place-items-center"
                style={{ background: 'var(--tint-success-bg)', color: 'var(--tint-success-fg)', borderRadius: 'var(--radius-md)' }}
              >
                <CheckCircle2 className="h-4 w-4" />
              </div>
            </div>
            <div className="tabular-nums mt-2 flex items-baseline gap-2">
              <span className="text-[26px] font-semibold tracking-tight leading-none" style={{ color: 'var(--color-ink)' }}>
                {dossierStats.total}
              </span>
              <span className="text-[11.5px] font-medium" style={{ color: 'var(--tint-success-fg)' }}>
                {dossierStats.fact} {vi ? 'xác nhận' : 'verified'}
              </span>
            </div>
            <div className="mt-3.5 flex h-1.5 w-full overflow-hidden gap-0.5" style={{ borderRadius: 'var(--radius-pill)', background: 'var(--color-canvas-soft)' }}>
              {dossierStats.total > 0 && (
                <>
                  <div style={{ width: `${(dossierStats.fact / dossierStats.total) * 100}%`, background: 'var(--color-semantic-success)' }} />
                  <div style={{ width: `${(dossierStats.inference / dossierStats.total) * 100}%`, background: 'var(--tint-warn-fg)' }} />
                  <div style={{ width: `${(dossierStats.verify / dossierStats.total) * 100}%`, background: 'var(--color-semantic-error)' }} />
                </>
              )}
            </div>
          </div>

          <button
            onClick={() => setFullGraphOpen(true)}
            className="surface-elevated surface-elevated-interactive p-4.5 text-left"
            style={{ borderRadius: 'var(--radius-lg)' }}
          >
            <div className="flex items-center justify-between gap-2">
              <span className="text-[12.5px] font-medium" style={{ color: 'var(--color-muted)' }}>
                {vi ? 'Mạng liên kết' : 'Entity graph'}
              </span>
              <div
                className="grid h-8 w-8 shrink-0 place-items-center"
                style={{ background: 'var(--tint-primary-bg)', color: 'var(--tint-primary-fg)', borderRadius: 'var(--radius-md)' }}
              >
                <Network className="h-4 w-4" />
              </div>
            </div>
            <div className="tabular-nums mt-2 flex items-baseline gap-2">
              <span className="text-[26px] font-semibold tracking-tight leading-none" style={{ color: 'var(--color-ink)' }}>
                {nodes.length}
              </span>
              <span className="text-[11.5px]" style={{ color: 'var(--color-muted)' }}>
                {edges.length} {vi ? 'liên kết' : 'links'}
              </span>
            </div>
            <div className="mt-3.5 flex h-1.5 w-full overflow-hidden gap-0.5" style={{ borderRadius: 'var(--radius-pill)', background: 'var(--color-canvas-soft)' }}>
              {nodes.length > 0 && (
                <>
                  <div style={{ width: `${(entityTypeBreakdown.person / nodes.length) * 100}%`, background: 'var(--color-primary)' }} />
                  <div style={{ width: `${(entityTypeBreakdown.org / nodes.length) * 100}%`, background: 'var(--tint-info-fg)' }} />
                  <div style={{ width: `${(entityTypeBreakdown.event / nodes.length) * 100}%`, background: 'var(--tint-warn-fg)' }} />
                  <div style={{ width: `${(entityTypeBreakdown.other / nodes.length) * 100}%`, background: 'var(--color-muted)' }} />
                </>
              )}
            </div>
          </button>

          <div
            role="button"
            tabIndex={0}
            onClick={openSourcesModal}
            onKeyDown={(e) => {
              if (e.key === 'Enter' || e.key === ' ') openSourcesModal()
            }}
            className="surface-elevated surface-elevated-interactive cursor-pointer p-4.5 text-left"
            style={{ borderRadius: 'var(--radius-lg)' }}
          >
            <div className="flex items-center justify-between gap-2">
              <div className="text-[12.5px] font-medium" style={{ color: 'var(--color-muted)' }}>
                {vi ? 'Nguồn gốc đối chiếu' : 'Primary sources'}
              </div>
              <div
                className="grid h-8 w-8 shrink-0 place-items-center"
                style={{ background: 'var(--tint-info-bg)', color: 'var(--tint-info-fg)', borderRadius: 'var(--radius-md)' }}
              >
                <Globe className="h-4 w-4" />
              </div>
            </div>
            <div className="tabular-nums mt-2 flex items-baseline gap-2">
              <span className="text-[26px] font-semibold tracking-tight leading-none" style={{ color: 'var(--color-ink)' }}>
                {uniqueSources.length}
              </span>
              <span className="text-[11.5px]" style={{ color: 'var(--color-muted)' }}>
                {vi ? 'URL hợp lệ' : 'verified URLs'}
              </span>
            </div>
            <div className="mt-3 flex flex-wrap items-center gap-1.5 overflow-hidden">
              {uniqueSources.slice(0, 2).map((s, idx) => (
                <a
                  key={idx}
                  href={s.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  onClick={(e) => e.stopPropagation()}
                  className="truncate px-2 py-0.5 font-mono text-[10px] hover:underline"
                  style={{
                    background: s.tier === 'official' ? 'var(--tint-success-bg)' : 'var(--color-canvas-soft)',
                    color: s.tier === 'official' ? 'var(--tint-success-fg)' : 'var(--color-body)',
                    borderRadius: 'var(--radius-xs)',
                  }}
                >
                  {formatHostname(s.url)}
                </a>
              ))}
              {uniqueSources.length > 0 && (
                <span className="ml-auto shrink-0 whitespace-nowrap text-[10.5px] font-medium" style={{ color: 'var(--color-primary)' }}>
                  {vi ? 'Kiểm tra' : 'Audit'}
                </span>
              )}
            </div>
          </div>

          <div className="surface-elevated p-4.5" style={{ borderRadius: 'var(--radius-lg)' }}>
            <div className="flex items-center justify-between gap-2">
              <div className="text-[12.5px] font-medium" style={{ color: 'var(--color-muted)' }}>
                {vi ? 'Báo cáo PDF & MCP' : 'Saved PDFs & MCP'}
              </div>
              <div
                className="grid h-8 w-8 shrink-0 place-items-center"
                style={{ background: 'var(--tint-purple-bg)', color: 'var(--tint-purple-fg)', borderRadius: 'var(--radius-md)' }}
              >
                <Sparkles className="h-4 w-4" />
              </div>
            </div>
            <div className="tabular-nums mt-2 flex items-baseline gap-2">
              <span className="text-[26px] font-semibold tracking-tight leading-none" style={{ color: 'var(--color-ink)' }}>
                {matchedExports.length || savedExports.length}
              </span>
              <span className="text-[11.5px]" style={{ color: 'var(--color-muted)' }}>
                PDF · {mcpEvents.length} {vi ? 'lệnh MCP' : 'MCP calls'}
              </span>
            </div>
            <div className="mt-3">
              {latestMatchedPdf ? (
                <button
                  onClick={() => setPreviewPdf(latestMatchedPdf)}
                  className="inline-flex items-center gap-1.5 text-[11.5px] font-medium hover:underline"
                  style={{ color: 'var(--color-primary)' }}
                >
                  <Eye className="h-3.5 w-3.5" />
                  <span>{vi ? 'Mở PDF mới nhất' : 'Preview latest PDF'}</span>
                </button>
              ) : (
                <span className="text-[11px]" style={{ color: 'var(--color-muted)' }}>
                  {vi ? 'Chưa có file PDF đã lưu' : 'No saved PDF yet'}
                </span>
              )}
            </div>
          </div>
        </section>

        {/* 3. Panoramic Two-Column Main Workspace */}
        <section className="grid grid-cols-1 gap-5 xl:grid-cols-12">
          {/* Left: Interactive Knowledge Graph + Entity Explorer */}
          <div className="surface-elevated flex flex-col overflow-hidden xl:col-span-5" style={{ borderRadius: 'var(--radius-lg)' }}>
            <div className="flex items-center justify-between gap-2 border-b px-4 py-2.5" style={{ borderColor: 'var(--color-hairline)' }}>
              <div className="flex min-w-0 items-center gap-2">
                <h3 className="truncate text-[13.5px] font-semibold" style={{ color: 'var(--color-ink)' }}>
                  {vi ? 'Mạng liên kết tương tác' : 'Interactive network'}
                </h3>
                <span className="tabular-nums shrink-0 font-mono text-[11px]" style={{ color: 'var(--color-muted)' }}>
                  {displayedNodes.length} · {displayedEdges.length}
                </span>
              </div>
              <div
                className="flex shrink-0 items-center gap-0.5 p-0.5 text-[10.5px]"
                style={{ background: 'var(--color-canvas-soft)', borderRadius: 'var(--radius-sm)' }}
              >
                <button
                  type="button"
                  onClick={() => setGraphScope('workspace')}
                  className="shrink-0 whitespace-nowrap px-2 py-0.5 font-medium transition-colors"
                  style={{
                    background: graphScope === 'workspace' ? 'var(--color-surface-card)' : 'transparent',
                    color: graphScope === 'workspace' ? 'var(--color-ink)' : 'var(--color-muted)',
                    borderRadius: 'var(--radius-xs)',
                  }}
                >
                  {vi ? 'Chuyên án này' : 'Workspace'}
                </button>
                <button
                  type="button"
                  onClick={() => setGraphScope('global')}
                  className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap px-2 py-0.5 font-medium transition-colors"
                  style={{
                    background: graphScope === 'global' ? 'var(--color-surface-card)' : 'transparent',
                    color: graphScope === 'global' ? 'var(--color-primary)' : 'var(--color-muted)',
                    borderRadius: 'var(--radius-xs)',
                  }}
                >
                  {loadingGlobalGraph && <Loader2 className="h-2.5 w-2.5 shrink-0 animate-spin" />}
                  <span>{vi ? 'Toàn bộ CSDL' : 'Global DB'}</span>
                </button>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-1.5 border-b px-3 py-2" style={{ borderColor: 'var(--color-hairline)' }}>
              <button
                type="button"
                onClick={() => setShowPredictions((v) => !v)}
                className="inline-flex h-6.5 shrink-0 items-center gap-1 whitespace-nowrap px-2 text-[10.5px] font-medium transition-colors"
                style={{
                  background: showPredictions ? 'var(--tint-purple-bg)' : 'var(--color-canvas-soft)',
                  color: showPredictions ? 'var(--tint-purple-fg)' : 'var(--color-muted)',
                  borderRadius: 'var(--radius-xs)',
                }}
                title={vi ? 'Bật/tắt các liên kết ẩn Adamic-Adar' : 'Toggle Adamic-Adar predicted links'}
              >
                <Sparkles className="h-3 w-3 shrink-0" />
                <span>
                  {vi ? 'Dự đoán ẩn' : 'Predicted'} ({graphIntel?.predicted_hidden_links?.length || 0})
                </span>
              </button>

              <button
                type="button"
                onClick={() => setColorByCommunity((v) => !v)}
                className="inline-flex h-6.5 shrink-0 items-center gap-1 whitespace-nowrap px-2 text-[10.5px] font-medium transition-colors"
                style={{
                  background: colorByCommunity ? 'var(--tint-primary-bg)' : 'var(--color-canvas-soft)',
                  color: colorByCommunity ? 'var(--tint-primary-fg)' : 'var(--color-muted)',
                  borderRadius: 'var(--radius-xs)',
                }}
                title={vi ? 'Tô màu thực thể theo cụm liên kết' : 'Color nodes by community'}
              >
                <Network className="h-3 w-3 shrink-0" />
                <span>
                  {vi ? 'Theo cụm' : 'Clusters'} ({graphIntel?.communities?.length || 0})
                </span>
              </button>

              {(graphIntel?.unverified_edges?.length || 0) > 0 && (
                <button
                  type="button"
                  onClick={() => {
                    setStudioTab('verify')
                    setFullGraphOpen(true)
                  }}
                  className="inline-flex h-6.5 shrink-0 items-center gap-1 whitespace-nowrap px-2 text-[10.5px] font-medium transition-colors"
                  style={{
                    background: 'var(--tint-warn-bg)',
                    color: 'var(--tint-warn-fg)',
                    borderRadius: 'var(--radius-xs)',
                  }}
                >
                  <ShieldCheck className="h-3 w-3 shrink-0" />
                  <span>
                    {vi ? 'Cần duyệt' : 'Verify'} ({graphIntel?.unverified_edges?.length})
                  </span>
                </button>
              )}

              <div className="ml-auto flex items-center gap-1">
                {loadingGraphIntel && <Loader2 className="h-3 w-3 animate-spin" style={{ color: 'var(--color-muted)' }} />}
                <button
                  type="button"
                  onClick={handleCopyGraphIntelMcpPrompt}
                  disabled={!wsId}
                  className="btn-secondary h-6.5 px-2 text-[10.5px] disabled:opacity-40"
                  title={vi ? 'Copy lệnh MCP phân tích & mở rộng đồ thị' : 'Copy Graph Intelligence MCP prompt'}
                >
                  <ClipboardCopy className="h-3 w-3 shrink-0" />
                  <span>MCP</span>
                </button>
                <button
                  type="button"
                  onClick={() => setFullGraphOpen(true)}
                  className="btn-secondary h-6.5 px-2 text-[10.5px]"
                  title={vi ? 'Mở Graph Studio toàn màn hình' : 'Open Full Graph Studio'}
                >
                  <Maximize2 className="h-3 w-3 shrink-0" />
                  <span>{vi ? 'Studio' : 'Studio'}</span>
                </button>
              </div>
            </div>

            {/* Hidden Shortest-Path Finder Strip */}
            <form
              onSubmit={handleFindShortestPath}
              className="flex flex-wrap items-center gap-1.5 border-b px-3 py-2"
              style={{ borderColor: 'var(--color-hairline)', background: 'var(--color-canvas-soft)' }}
            >
              <GitBranch className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--color-primary)' }} />
              <input
                value={pathSource}
                onChange={(e) => setPathSource(e.target.value)}
                placeholder={vi ? 'Thực thể nguồn...' : 'Source entity...'}
                className="h-7 min-w-[96px] flex-1 border px-2 text-[11px] outline-none"
                style={{
                  background: 'var(--color-surface-card)',
                  borderColor: 'var(--color-hairline)',
                  borderRadius: 'var(--radius-xs)',
                  color: 'var(--color-ink)',
                }}
              />
              <ArrowRight className="h-3 w-3 shrink-0" style={{ color: 'var(--color-muted)' }} />
              <input
                value={pathTarget}
                onChange={(e) => setPathTarget(e.target.value)}
                placeholder={vi ? 'Thực thể đích...' : 'Target entity...'}
                className="h-7 min-w-[96px] flex-1 border px-2 text-[11px] outline-none"
                style={{
                  background: 'var(--color-surface-card)',
                  borderColor: 'var(--color-hairline)',
                  borderRadius: 'var(--radius-xs)',
                  color: 'var(--color-ink)',
                }}
              />
              <button
                type="submit"
                disabled={findingPath || !pathSource.trim() || !pathTarget.trim()}
                className="btn-primary h-7 shrink-0 whitespace-nowrap px-2.5 text-[11px] disabled:opacity-40"
              >
                {findingPath ? '...' : vi ? 'Tìm nối ẩn' : 'Find path'}
              </button>
              {pathResult && (
                <button
                  type="button"
                  onClick={() => setPathResult(null)}
                  className="p-1"
                  style={{ color: 'var(--color-muted)' }}
                  title={vi ? 'Xóa đánh dấu đường đi' : 'Clear path highlight'}
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              )}
            </form>

            {pathResult && (
              <div
                className="border-b px-3 py-2 text-[11px]"
                style={{
                  borderColor: 'var(--color-hairline)',
                  background: pathResult.path_count > 0 ? 'var(--tint-success-bg)' : 'var(--tint-warn-bg)',
                  color: pathResult.path_count > 0 ? 'var(--tint-success-fg)' : 'var(--tint-warn-fg)',
                }}
              >
                {pathResult.path_count > 0 ? (
                  <div className="space-y-1">
                    <div className="flex items-center justify-between gap-2 font-medium">
                      <span>
                        {vi
                          ? `Tìm thấy ${pathResult.path_count} chuỗi nối (${activeHighlightedPath?.hops || 0} chặng)`
                          : `${pathResult.path_count} path(s) found`}
                      </span>
                      {pathResult.path_count > 1 && (
                        <div className="flex items-center gap-1">
                          {pathResult.paths.map((_, idx) => (
                            <button
                              key={idx}
                              type="button"
                              onClick={() => setActivePathIdx(idx)}
                              className="px-1.5 py-0.5 text-[10px]"
                              style={{
                                background: idx === activePathIdx ? 'var(--color-surface-card)' : 'transparent',
                                borderRadius: 'var(--radius-xs)',
                              }}
                            >
                              #{idx + 1}
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                    {activeHighlightedPath && (
                      <div className="flex flex-wrap items-center gap-1 text-[10.5px]">
                        {activeHighlightedPath.nodes.map((nd, idx) => (
                          <span key={`${nd.id}-${idx}`} className="inline-flex items-center gap-1">
                            <span
                              className="px-1.5 py-0.5 font-semibold"
                              style={{ background: 'var(--color-surface-card)', borderRadius: 'var(--radius-xs)' }}
                            >
                              {nd.label}
                            </span>
                            {idx < activeHighlightedPath.steps.length && (
                              <span className="inline-flex items-center gap-0.5 font-mono text-[10px] opacity-85">
                                <ArrowRight className="h-2.5 w-2.5 shrink-0" />
                                <span>{activeHighlightedPath.steps[idx].relation.replace(/_/g, ' ').toLowerCase()}</span>
                                <ArrowRight className="h-2.5 w-2.5 shrink-0" />
                              </span>
                            )}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                ) : (
                  <span>{pathResult.error || (vi ? 'Không tìm thấy đường nối phù hợp.' : 'No connection chain found.')}</span>
                )}
              </div>
            )}

            <InteractiveGraph
              lang={lang}
              nodes={displayedNodes}
              edges={displayedEdges}
              selectedNodeId={selectedNodeId}
              selectedEdgeId={selectedEdgeId}
              selectedPredictionKey={selectedPrediction?.pair_key || null}
              highlightedNodeIds={highlightedNodeIds}
              highlightedEdgeKeys={highlightedEdgeKeys}
              predictedLinks={graphIntel?.predicted_hidden_links || []}
              showPredictions={showPredictions}
              communityMap={graphIntel?.node_community_map || {}}
              colorByCommunity={colorByCommunity}
              onSelectNode={handleSelectNodeClean}
              onSelectEdge={handleSelectEdgeClean}
              onSelectPrediction={handleSelectPredictionClean}
              onOpenFullModal={() => setFullGraphOpen(true)}
            />

            {/* Filter Tabs */}
            <div className="flex flex-wrap items-center gap-1 border-b px-3 py-2" style={{ borderColor: 'var(--color-hairline)' }}>
              {(
                [
                  ['ALL', vi ? 'Tất cả' : 'All'],
                  ['Person', vi ? 'Cá nhân' : 'Person'],
                  ['Org', vi ? 'Tổ chức' : 'Org'],
                  ['Event', vi ? 'Sự kiện' : 'Event'],
                  ['OTHER', vi ? 'Khác' : 'Other'],
                ] as Array<[NodeTypeFilter, string]>
              ).map(([k, lbl]) => {
                const active = nodeTypeFilter === k
                return (
                  <button
                    key={k}
                    onClick={() => setNodeTypeFilter(k)}
                    className="shrink-0 whitespace-nowrap px-2 py-0.5 text-[11px] font-medium transition-colors"
                    style={{
                      background: active ? 'var(--color-surface-strong)' : 'transparent',
                      color: active ? 'var(--color-ink)' : 'var(--color-muted)',
                      borderRadius: 'var(--radius-sm)',
                    }}
                  >
                    {lbl}
                  </button>
                )
              })}
              {(selectedNodeId || selectedEdgeId || selectedPrediction) && (
                <button
                  onClick={() => {
                    setSelectedNodeId(null)
                    setSelectedEdgeId(null)
                    setSelectedPrediction(null)
                  }}
                  className="ml-auto inline-flex shrink-0 items-center gap-1 whitespace-nowrap px-2 py-0.5 text-[11px] font-medium"
                  style={{ color: 'var(--color-primary)' }}
                >
                  <X className="h-3 w-3" />
                  <span>{vi ? 'Bỏ chọn' : 'Clear'}</span>
                </button>
              )}
            </div>

            {/* Selected Node / Edge / Prediction Inspector OR Entity List */}
            <div className="max-h-[420px] flex-1 overflow-y-auto">
              {renderGraphInspectorPanel()}
            </div>
          </div>

          {/* Right: Co-Curated Dossier (Card View vs Compact Table View) */}
          <div className="surface-elevated flex flex-col overflow-hidden xl:col-span-7" style={{ borderRadius: 'var(--radius-lg)' }}>
            <div className="flex flex-wrap items-center justify-between gap-2 border-b px-4 py-3" style={{ borderColor: 'var(--color-hairline)' }}>
              <h3 className="text-[13.5px] font-semibold" style={{ color: 'var(--color-ink)' }}>
                {vi ? 'Hồ sơ đã ghi nhận' : 'Recorded findings'}
              </h3>
              <div className="flex items-center gap-2">
                <div
                  className="inline-flex h-7 items-center border p-0.5"
                  style={{
                    background: 'var(--color-canvas-soft)',
                    borderColor: 'var(--color-hairline)',
                    borderRadius: 'var(--radius-sm)',
                  }}
                >
                  <button
                    onClick={() => setDossierViewMode('cards')}
                    className="inline-flex h-5.5 items-center gap-1 px-2 text-[11px] font-medium"
                    style={{
                      background: dossierViewMode === 'cards' ? 'var(--color-surface-card)' : 'transparent',
                      color: dossierViewMode === 'cards' ? 'var(--color-ink)' : 'var(--color-muted)',
                      borderRadius: 'var(--radius-xs)',
                    }}
                  >
                    <LayoutGrid className="h-3 w-3" />
                    <span>{vi ? 'Thẻ' : 'Cards'}</span>
                  </button>
                  <button
                    onClick={() => setDossierViewMode('table')}
                    className="inline-flex h-5.5 items-center gap-1 px-2 text-[11px] font-medium"
                    style={{
                      background: dossierViewMode === 'table' ? 'var(--color-surface-card)' : 'transparent',
                      color: dossierViewMode === 'table' ? 'var(--color-ink)' : 'var(--color-muted)',
                      borderRadius: 'var(--radius-xs)',
                    }}
                  >
                    <Table2 className="h-3 w-3" />
                    <span>{vi ? 'Bảng' : 'Table'}</span>
                  </button>
                </div>

                <button
                  onClick={() => setAddFormOpen((v) => !v)}
                  disabled={!wsId}
                  className="btn-secondary inline-flex h-7 items-center gap-1 px-2.5 text-[11.5px] disabled:opacity-40"
                >
                  <Plus className="h-3.5 w-3.5" style={{ color: 'var(--color-primary)' }} />
                  <span>{vi ? 'Thêm ghi chú' : 'Add note'}</span>
                </button>
              </div>
            </div>

            {addFormOpen && (
              <form
                onSubmit={handleAddHumanDossier}
                className="space-y-2 border-b px-4 py-3"
                style={{ borderColor: 'var(--color-hairline)', background: 'var(--color-canvas-soft)' }}
              >
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-[11px] font-medium" style={{ color: 'var(--color-body)' }}>
                    {vi ? 'Trạng thái:' : 'Status:'}
                  </span>
                  {(
                    [
                      ['[CẦN XÁC MINH]', vi ? 'Cần kiểm tra thêm' : 'Needs verification'],
                      ['[SỰ THẬT]', vi ? 'Đã xác nhận' : 'Verified'],
                      ['', vi ? 'Ghi chú thường' : 'Plain note'],
                    ] as Array<['[SỰ THẬT]' | '[CẦN XÁC MINH]' | '', string]>
                  ).map(([val, lbl]) => (
                    <button
                      type="button"
                      key={lbl}
                      onClick={() => setNewPrefix(val)}
                      className="border px-2 py-0.5 text-[11px]"
                      style={{
                        background: newPrefix === val ? 'var(--color-surface-strong)' : 'var(--color-surface-card)',
                        borderColor: 'var(--color-hairline-strong)',
                        borderRadius: 'var(--radius-xs)',
                        color: 'var(--color-ink)',
                      }}
                    >
                      {lbl}
                    </button>
                  ))}
                </div>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  <input
                    value={newKey}
                    onChange={(e) => setNewKey(e.target.value)}
                    placeholder={vi ? 'Tiêu đề mục (vd: Gói thầu QĐ 3259)' : 'Item title'}
                    className="h-8 border px-2.5 text-[12px] outline-none"
                    style={{
                      background: 'var(--color-surface-card)',
                      borderColor: 'var(--color-hairline)',
                      borderRadius: 'var(--radius-sm)',
                      color: 'var(--color-ink)',
                    }}
                    required
                  />
                  <input
                    value={newUrl}
                    onChange={(e) => setNewUrl(e.target.value)}
                    placeholder={vi ? 'Đường dẫn nguồn https://... (tùy chọn)' : 'Source URL (optional)'}
                    className="h-8 border px-2.5 font-mono text-[11px] outline-none"
                    style={{
                      background: 'var(--color-surface-card)',
                      borderColor: 'var(--color-hairline)',
                      borderRadius: 'var(--radius-sm)',
                      color: 'var(--color-ink)',
                    }}
                  />
                </div>
                <textarea
                  value={newVal}
                  onChange={(e) => setNewVal(e.target.value)}
                  rows={2}
                  placeholder={vi ? 'Nhập thông tin đã kiểm chứng hoặc điểm cần Agent kiểm tra...' : 'Enter verified facts or verification lead...'}
                  className="w-full border p-2 text-[12px] outline-none"
                  style={{
                    background: 'var(--color-surface-card)',
                    borderColor: 'var(--color-hairline)',
                    borderRadius: 'var(--radius-sm)',
                    color: 'var(--color-ink)',
                  }}
                  required
                />
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                  <input
                    value={newSubject}
                    onChange={(e) => setNewSubject(e.target.value)}
                    placeholder={vi ? 'Người/Đơn vị liên quan' : 'Related entity'}
                    className="h-8 border px-2.5 text-[12px] outline-none"
                    style={{
                      background: 'var(--color-surface-card)',
                      borderColor: 'var(--color-hairline)',
                      borderRadius: 'var(--radius-sm)',
                      color: 'var(--color-ink)',
                    }}
                  />
                  <input
                    value={newRelation}
                    onChange={(e) => setNewRelation(e.target.value)}
                    placeholder={vi ? 'Vai trò' : 'Role'}
                    className="h-8 border px-2.5 text-[12px] outline-none"
                    style={{
                      background: 'var(--color-surface-card)',
                      borderColor: 'var(--color-hairline)',
                      borderRadius: 'var(--radius-sm)',
                      color: 'var(--color-ink)',
                    }}
                  />
                  <div className="flex items-center justify-end gap-1.5">
                    <button type="button" onClick={() => setAddFormOpen(false)} className="btn-secondary h-8 px-2.5 text-[12px]">
                      {vi ? 'Hủy' : 'Cancel'}
                    </button>
                    <button type="submit" disabled={savingNew} className="btn-primary h-8 px-3 text-[12px] disabled:opacity-50">
                      {savingNew ? '...' : vi ? 'Lưu' : 'Save'}
                    </button>
                  </div>
                </div>
              </form>
            )}

            {/* Search & Filter Bar */}
            <div className="space-y-2 border-b px-4 py-2.5" style={{ borderColor: 'var(--color-hairline)' }}>
              <div className="flex flex-wrap items-center gap-2">
                <div
                  className="flex min-w-[200px] flex-1 items-center gap-2 border px-2.5 py-1.5"
                  style={{
                    background: 'var(--color-canvas)',
                    borderColor: 'var(--color-hairline)',
                    borderRadius: 'var(--radius-sm)',
                  }}
                >
                  <Search className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--color-muted)' }} />
                  <input
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    placeholder={vi ? 'Tìm gói thầu, mã số thuế, quyết định, bệnh viện...' : 'Search lots, tax IDs, decisions...'}
                    className="w-full bg-transparent text-[12px] outline-none"
                    style={{ color: 'var(--color-ink)' }}
                  />
                  {searchQuery && (
                    <button onClick={() => setSearchQuery('')} style={{ color: 'var(--color-muted)' }}>
                      <X className="h-3 w-3" />
                    </button>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-1">
                  {(
                    [
                      ['ALL', vi ? `Tất cả (${dossierStats.total})` : `All (${dossierStats.total})`],
                      ['FACT', vi ? `Xác nhận (${dossierStats.fact})` : `Verified (${dossierStats.fact})`],
                      ['INFERENCE', vi ? `Suy luận (${dossierStats.inference})` : `Inferred (${dossierStats.inference})`],
                      ['VERIFY', vi ? `Cần kiểm tra (${dossierStats.verify})` : `Check (${dossierStats.verify})`],
                    ] as Array<[EpistemicFilter, string]>
                  ).map(([k, lbl]) => {
                    const active = epistemicFilter === k
                    return (
                      <button
                        key={k}
                        onClick={() => setEpistemicFilter(k)}
                        className="tabular-nums shrink-0 whitespace-nowrap px-2 py-1 text-[11px] font-medium transition-colors"
                        style={{
                          background: active ? 'var(--color-surface-strong)' : 'transparent',
                          color: active ? 'var(--color-ink)' : 'var(--color-muted)',
                          borderRadius: 'var(--radius-sm)',
                        }}
                      >
                        {lbl}
                      </button>
                    )
                  })}
                </div>
              </div>

              {(uniqueSubjects.length > 0 || selectedNode) && (
                <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                  <button
                    onClick={() => setSubjectFilter('ALL')}
                    className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap border px-2 py-0.5"
                    style={{
                      background: subjectFilter === 'ALL' ? 'var(--color-surface-strong)' : 'transparent',
                      borderColor: 'var(--color-hairline)',
                      borderRadius: 'var(--radius-pill)',
                      color: subjectFilter === 'ALL' ? 'var(--color-ink)' : 'var(--color-muted)',
                    }}
                  >
                    <Users className="h-2.5 w-2.5 shrink-0" />
                    <span>{vi ? 'Mọi đối tượng' : 'All'}</span>
                  </button>
                  <button
                    onClick={() => setSubjectFilter('PRIMARY')}
                    className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap border px-2 py-0.5"
                    style={{
                      background: subjectFilter === 'PRIMARY' ? 'var(--color-surface-strong)' : 'transparent',
                      borderColor: 'var(--color-hairline)',
                      borderRadius: 'var(--radius-pill)',
                      color: subjectFilter === 'PRIMARY' ? 'var(--color-ink)' : 'var(--color-muted)',
                    }}
                  >
                    <User className="h-2.5 w-2.5 shrink-0" />
                    <span>{vi ? 'Đối tượng chính' : 'Primary'}</span>
                  </button>
                  {uniqueSubjects.slice(0, 5).map((sub) => (
                    <button
                      key={sub}
                      onClick={() => setSubjectFilter((prev) => (prev === sub ? 'ALL' : sub))}
                      className="shrink-0 whitespace-nowrap border px-2 py-0.5"
                      style={{
                        background: subjectFilter === sub ? 'var(--color-surface-strong)' : 'transparent',
                        borderColor: 'var(--color-hairline)',
                        borderRadius: 'var(--radius-pill)',
                        color: subjectFilter === sub ? 'var(--color-ink)' : 'var(--color-muted)',
                      }}
                    >
                      {sub}
                    </button>
                  ))}
                  {selectedNode && (
                    <button
                      onClick={() => setSelectedNodeId(null)}
                      className="ml-auto inline-flex shrink-0 items-center gap-1 whitespace-nowrap px-2 py-0.5 font-medium"
                      style={{
                        background: 'var(--tint-primary-bg)',
                        color: 'var(--tint-primary-fg)',
                        borderRadius: 'var(--radius-pill)',
                      }}
                    >
                      <span>{selectedNode.label}</span>
                      <X className="h-2.5 w-2.5 shrink-0" />
                    </button>
                  )}
                </div>
              )}

              {timelineMilestones.length > 0 && (
                <div className="flex items-center gap-1.5 overflow-x-auto pt-0.5 pb-0.5 text-[11px]">
                  <span className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap font-medium" style={{ color: 'var(--color-muted)' }}>
                    <Calendar className="h-3 w-3 shrink-0" />
                    <span>{vi ? 'Mốc thời gian:' : 'Timeline:'}</span>
                  </span>
                  {timelineMilestones.map((m) => {
                    const active = yearFilter === m.year
                    return (
                      <button
                        key={m.year}
                        type="button"
                        onClick={() => setYearFilter((prev) => (prev === m.year ? null : m.year))}
                        className="tabular-nums shrink-0 whitespace-nowrap border px-2 py-0.5 font-mono text-[10.5px] transition-colors"
                        style={{
                          background: active ? 'var(--tint-primary-bg)' : 'var(--color-canvas)',
                          borderColor: active ? 'var(--color-primary)' : 'var(--color-hairline)',
                          color: active ? 'var(--tint-primary-fg)' : 'var(--color-body)',
                          borderRadius: 'var(--radius-pill)',
                        }}
                      >
                        {m.year} · {m.count}
                      </button>
                    )
                  })}
                  {yearFilter && (
                    <button
                      type="button"
                      onClick={() => setYearFilter(null)}
                      className="inline-flex shrink-0 items-center gap-0.5 whitespace-nowrap px-1.5 py-0.5 text-[10.5px] font-medium hover:underline"
                      style={{ color: 'var(--color-primary)' }}
                    >
                      <X className="h-2.5 w-2.5 shrink-0" />
                      <span>{vi ? 'Tất cả năm' : 'All years'}</span>
                    </button>
                  )}
                </div>
              )}
            </div>

            {/* Cards OR Table Dossier View */}
            <div className="max-h-[590px] flex-1 overflow-y-auto">
              {filteredDossier.length === 0 ? (
                <div className="px-4 py-12 text-center text-[13px]" style={{ color: 'var(--color-muted)' }}>
                  {dossierItems.length === 0
                    ? vi
                      ? 'Chưa có mục nào được lưu. Bấm "Thêm ghi chú" hoặc chạy Agent qua MCP.'
                      : 'No saved items yet.'
                    : vi
                      ? 'Không có mục nào khớp bộ lọc.'
                      : 'No matching items.'}
                </div>
              ) : dossierViewMode === 'table' ? (
                <table className="w-full border-collapse text-left text-[12px]">
                  <thead
                    className="sticky top-0 border-b text-[11px] font-medium"
                    style={{
                      background: 'var(--color-canvas-soft)',
                      borderColor: 'var(--color-hairline)',
                      color: 'var(--color-muted)',
                    }}
                  >
                    <tr>
                      <th className="px-3.5 py-2">{vi ? 'Trạng thái' : 'Status'}</th>
                      <th className="px-3 py-2">{vi ? 'Hạng mục' : 'Field'}</th>
                      <th className="px-3 py-2">{vi ? 'Nội dung' : 'Detail'}</th>
                      <th className="px-3.5 py-2">{vi ? 'Nguồn' : 'Source'}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y" style={{ borderColor: 'var(--color-hairline)' }}>
                    {filteredDossier.map((it) => {
                      const tag = detectEpistemicTag(it.field_value)
                      const ext = safeExternalUrl(it.source_url)
                      return (
                        <tr key={it.id} className="agy-menu-item align-top" style={{ borderColor: 'var(--color-hairline)' }}>
                          <td className="px-3.5 py-2.5 whitespace-nowrap">
                            {tag === 'FACT' && (
                              <span className="px-1.5 py-0.5 text-[10px] font-medium" style={{ background: 'var(--tint-success-bg)', color: 'var(--tint-success-fg)', borderRadius: 'var(--radius-xs)' }}>
                                {vi ? 'Xác nhận' : 'Verified'}
                              </span>
                            )}
                            {tag === 'INFERENCE' && (
                              <span className="px-1.5 py-0.5 text-[10px] font-medium" style={{ background: 'var(--tint-warn-bg)', color: 'var(--tint-warn-fg)', borderRadius: 'var(--radius-xs)' }}>
                                {vi ? 'Suy luận' : 'Inferred'}
                              </span>
                            )}
                            {tag === 'VERIFY' && (
                              <span className="px-1.5 py-0.5 text-[10px] font-medium" style={{ background: 'var(--tint-error-bg)', color: 'var(--tint-error-fg)', borderRadius: 'var(--radius-xs)' }}>
                                {vi ? 'Kiểm tra' : 'Check'}
                              </span>
                            )}
                          </td>
                          <td className="px-3 py-2.5 font-medium" style={{ color: 'var(--color-ink)' }}>
                            {it.field_key}
                            {it.subject_name && (
                              <div className="mt-0.5 text-[10.5px] font-normal" style={{ color: 'var(--color-muted)' }}>
                                {it.subject_name}
                              </div>
                            )}
                          </td>
                          <td className="px-3 py-2.5 leading-relaxed" style={{ color: 'var(--color-body)' }}>
                            {stripEpistemicTag(it.field_value)}
                          </td>
                          <td className="px-3.5 py-2.5 whitespace-nowrap font-mono text-[10.5px]">
                            {ext ? (
                              <a href={ext} target="_blank" rel="noopener noreferrer" className="hover:underline" style={{ color: 'var(--color-primary)' }}>
                                {formatHostname(ext)}
                              </a>
                            ) : (
                              <span style={{ color: 'var(--color-muted)' }}>-</span>
                            )}
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              ) : (
                <div className="divide-y" style={{ borderColor: 'var(--color-hairline)' }}>
                  {filteredDossier.map((it) => {
                    const tag = detectEpistemicTag(it.field_value)
                    const ext = safeExternalUrl(it.source_url)
                    const isEditing = editingId === it.id
                    return (
                      <div
                        key={it.id}
                        className="agy-menu-item px-4 py-3.5"
                        style={{
                          borderColor: 'var(--color-hairline)',
                          borderLeft:
                            tag === 'FACT'
                              ? '3px solid var(--color-semantic-success)'
                              : tag === 'INFERENCE'
                                ? '3px solid var(--tint-warn-fg)'
                                : tag === 'VERIFY'
                                  ? '3px solid var(--color-semantic-error)'
                                  : '3px solid var(--color-hairline)',
                        }}
                      >
                        {isEditing ? (
                          <div className="space-y-2">
                            <input
                              value={editKey}
                              onChange={(e) => setEditKey(e.target.value)}
                              className="h-8 w-full border px-2 text-[12px] font-medium outline-none"
                              style={{
                                background: 'var(--color-canvas)',
                                borderColor: 'var(--color-hairline)',
                                borderRadius: 'var(--radius-sm)',
                                color: 'var(--color-ink)',
                              }}
                            />
                            <textarea
                              value={editVal}
                              onChange={(e) => setEditVal(e.target.value)}
                              rows={3}
                              className="w-full border p-2 text-[12px] outline-none"
                              style={{
                                background: 'var(--color-canvas)',
                                borderColor: 'var(--color-hairline)',
                                borderRadius: 'var(--radius-sm)',
                                color: 'var(--color-ink)',
                              }}
                            />
                            <div className="flex justify-end gap-1.5">
                              <button onClick={() => setEditingId(null)} className="btn-secondary h-7 px-2 text-[11px]">
                                {vi ? 'Hủy' : 'Cancel'}
                              </button>
                              <button onClick={() => handleSaveInlineEdit(it.id)} className="btn-primary h-7 px-2.5 text-[11px]">
                                <Check className="inline h-3 w-3" /> {vi ? 'Lưu' : 'Save'}
                              </button>
                            </div>
                          </div>
                        ) : (
                          <>
                            <div className="flex items-start justify-between gap-2">
                              <div className="flex min-w-0 flex-wrap items-center gap-1.5">
                                {tag === 'FACT' && (
                                  <span
                                    className="px-2 py-0.5 text-[10.5px] font-medium"
                                    style={{ background: 'var(--tint-success-bg)', color: 'var(--tint-success-fg)', borderRadius: 'var(--radius-xs)' }}
                                  >
                                    {vi ? 'Đã xác nhận' : 'Verified'}
                                  </span>
                                )}
                                {tag === 'INFERENCE' && (
                                  <span
                                    className="px-2 py-0.5 text-[10.5px] font-medium"
                                    style={{ background: 'var(--tint-warn-bg)', color: 'var(--tint-warn-fg)', borderRadius: 'var(--radius-xs)' }}
                                  >
                                    {vi ? 'Suy luận' : 'Inferred'}
                                  </span>
                                )}
                                {tag === 'VERIFY' && (
                                  <span
                                    className="px-2 py-0.5 text-[10.5px] font-medium"
                                    style={{ background: 'var(--tint-error-bg)', color: 'var(--tint-error-fg)', borderRadius: 'var(--radius-xs)' }}
                                  >
                                    {vi ? 'Cần kiểm tra' : 'Needs check'}
                                  </span>
                                )}
                                <span className="text-[13px] font-semibold" style={{ color: 'var(--color-ink)' }}>
                                  {it.field_key}
                                </span>
                                {it.subject_name && (
                                  <span className="text-[11px]" style={{ color: 'var(--color-muted)' }}>
                                    · {it.subject_name}
                                    {it.subject_relation ? ` (${it.subject_relation})` : ''}
                                  </span>
                                )}
                              </div>

                              <div className="flex shrink-0 items-center gap-1">
                                {tag === 'VERIFY' && wsId && (
                                  <button
                                    onClick={() =>
                                      copyText(
                                        `Kiểm tra mục [CẦN XÁC MINH] trong workspace_id "${wsId}":\n- ${it.field_key}: ${it.field_value}\nDùng dupin_batch_pipeline / dupin_read_doc_cached (exact_word=true) đối chiếu tài liệu gốc rồi cập nhật lại vào dupin_save_dossier.`,
                                        vi ? 'Đã copy lệnh kiểm tra cho Agent' : 'Copied check prompt',
                                      )
                                    }
                                    className="border px-2 py-0.5 text-[10.5px] font-medium"
                                    style={{
                                      background: 'var(--tint-primary-bg)',
                                      borderColor: 'transparent',
                                      borderRadius: 'var(--radius-xs)',
                                      color: 'var(--tint-primary-fg)',
                                    }}
                                  >
                                    {vi ? 'Nhờ Agent kiểm tra' : 'Check via Agent'}
                                  </button>
                                )}
                                <button
                                  onClick={() => {
                                    setEditingId(it.id)
                                    setEditKey(it.field_key)
                                    setEditVal(it.field_value)
                                  }}
                                  className="p-1"
                                  style={{ color: 'var(--color-muted)' }}
                                  title={vi ? 'Sửa' : 'Edit'}
                                >
                                  <Pencil className="h-3 w-3" />
                                </button>
                                <button
                                  onClick={() => handleDeleteDossierItem(it.id)}
                                  className="p-1"
                                  style={{ color: 'var(--color-muted)' }}
                                  title={vi ? 'Xóa' : 'Delete'}
                                >
                                  <Trash2 className="h-3 w-3" />
                                </button>
                              </div>
                            </div>

                            <p className="mt-1.5 whitespace-pre-wrap text-[12.5px] leading-relaxed" style={{ color: 'var(--color-body)' }}>
                              {stripEpistemicTag(it.field_value)}
                            </p>

                            {ext && (() => {
                              const normKey = decodeURIComponent(ext).trim().replace(/\/+$/, '').toLowerCase()
                              const snap = evidenceByUrl.get(normKey) || evidenceByUrl.get(ext.trim().replace(/\/+$/, '').toLowerCase())
                              return (
                                <div className="mt-2 flex flex-wrap items-center gap-1.5">
                                  <a
                                    href={ext}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap px-2 py-0.5 font-mono text-[10.5px] hover:underline"
                                    style={{
                                      background: 'var(--color-canvas-soft)',
                                      color: 'var(--color-body)',
                                      borderRadius: 'var(--radius-xs)',
                                    }}
                                  >
                                    <ExternalLink className="h-2.5 w-2.5 shrink-0" />
                                    <span>{formatHostname(ext)}</span>
                                  </a>
                                  {snap ? (
                                    <a
                                      href={snap.view_url}
                                      target="_blank"
                                      rel="noopener noreferrer"
                                      className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap px-2 py-0.5 font-mono text-[10px] font-medium hover:underline"
                                      style={{
                                        background: 'var(--tint-success-bg)',
                                        color: 'var(--tint-success-fg)',
                                        borderRadius: 'var(--radius-xs)',
                                      }}
                                      title={vi ? `Bản lưu bất biến SHA-256: ${snap.content_sha256}` : `Immutable SHA-256: ${snap.content_sha256}`}
                                    >
                                      <Lock className="h-2.5 w-2.5 shrink-0" />
                                      <span>SHA-256: {snap.sha256_short.slice(0, 8)}</span>
                                    </a>
                                  ) : (
                                    wsId && (
                                      <button
                                        onClick={() => handleArchiveSource(ext, it.field_key)}
                                        disabled={archivingUrl === ext}
                                        className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap px-2 py-0.5 text-[10px] font-medium transition-colors hover:underline disabled:opacity-50"
                                        style={{
                                          background: 'var(--tint-info-bg)',
                                          color: 'var(--tint-info-fg)',
                                          borderRadius: 'var(--radius-xs)',
                                        }}
                                        title={vi ? 'Đóng băng bản sao SHA-256 phòng link gốc bị gỡ' : 'Archive offline SHA-256 snapshot'}
                                      >
                                        <Lock className="h-2.5 w-2.5 shrink-0" />
                                        <span>{archivingUrl === ext ? (vi ? 'Đang lưu...' : 'Saving...') : vi ? 'Lưu chứng cứ' : 'Archive proof'}</span>
                                      </button>
                                    )
                                  )}
                                </div>
                              )
                            })()}
                          </>
                        )}
                      </div>
                    )
                  })}
                </div>
              )}
            </div>
          </div>
        </section>

        {/* 3.5 Cross-Workspace Anchor & Entity Links */}
        <section className="surface-elevated overflow-hidden" style={{ borderRadius: 'var(--radius-lg)' }}>
          <div
            className="flex items-center justify-between gap-3 border-b px-4 py-2.5"
            style={{ borderColor: 'var(--color-hairline)' }}
          >
            <div className="flex items-center gap-2">
              <Link2 className="h-3.5 w-3.5" style={{ color: 'var(--color-primary)' }} />
              <h3 className="text-[12.5px] font-semibold" style={{ color: 'var(--color-ink)' }}>
                {vi ? 'Liên kết chéo giữa các chuyên án' : 'Cross-case links'}
              </h3>
              <span
                className="tabular-nums px-1.5 py-0.5 text-[10.5px] font-medium"
                style={{
                  background: crossLinks.length > 0 ? 'var(--tint-primary-bg)' : 'var(--color-canvas-soft)',
                  color: crossLinks.length > 0 ? 'var(--tint-primary-fg)' : 'var(--color-muted)',
                  borderRadius: 'var(--radius-pill)',
                }}
              >
                {crossLinks.length}
              </span>
            </div>
            <span className="text-[11px]" style={{ color: 'var(--color-muted)' }}>
              {vi
                ? 'Tự động phát hiện MST, thực thể, ORCID và nguồn trùng khớp trong cơ sở dữ liệu'
                : 'Shared entities, Tax IDs, ORCIDs and URLs across workspaces'}
            </span>
          </div>

          {crossLinks.length === 0 ? (
            <div className="px-4 py-3 text-[12px]" style={{ color: 'var(--color-muted)' }}>
              {vi
                ? 'Chưa phát hiện thực thể hoặc mã số thuế trùng khớp với các chuyên án khác.'
                : 'No overlapping entities or Tax IDs detected with other workspaces yet.'}
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-3 p-4 md:grid-cols-2">
              {crossLinks.slice(0, 6).map((lk) => (
                <div
                  key={lk.target_workspace_id}
                  className="flex flex-col justify-between gap-2.5 border p-3.5"
                  style={{
                    borderColor: 'var(--color-hairline)',
                    background: 'var(--color-canvas-soft)',
                    borderRadius: 'var(--radius-md)',
                  }}
                >
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <div className="truncate text-[13px] font-semibold" style={{ color: 'var(--color-ink)' }}>
                        {lk.target_workspace_name}
                      </div>
                      <div className="tabular-nums mt-0.5 font-mono text-[10.5px]" style={{ color: 'var(--color-muted)' }}>
                        {lk.match_count} {vi ? 'điểm giao cắt' : 'shared anchors'} · score {lk.match_score}
                      </div>
                    </div>
                    {onSelectWorkspace && (
                      <button
                        onClick={() => onSelectWorkspace(lk.target_workspace_id)}
                        className="btn-secondary inline-flex h-7 shrink-0 items-center gap-1 px-2.5 text-[11px]"
                      >
                        <span>{vi ? 'Mở chuyên án' : 'Open case'}</span>
                        <ArrowRight className="h-3 w-3" />
                      </button>
                    )}
                  </div>

                  <div className="flex flex-wrap gap-1.5">
                    {lk.shared_anchors.slice(0, 6).map((anc, aIdx) => {
                      const isTax = anc.kind === 'tax_id'
                      const isId = anc.kind === 'orcid' || anc.kind === 'email'
                      const isUrl = anc.kind === 'source_url'
                      const bg = isTax
                        ? 'var(--tint-warn-bg)'
                        : isId
                          ? 'var(--tint-info-bg)'
                          : isUrl
                            ? 'var(--tint-success-bg)'
                            : 'var(--tint-primary-bg)'
                      const fg = isTax
                        ? 'var(--tint-warn-fg)'
                        : isId
                          ? 'var(--tint-info-fg)'
                          : isUrl
                            ? 'var(--tint-success-fg)'
                            : 'var(--tint-primary-fg)'
                      const kindLabel =
                        anc.kind === 'tax_id'
                          ? 'MST'
                          : anc.kind === 'orcid'
                            ? 'ORCID'
                            : anc.kind === 'email'
                              ? 'Email'
                              : anc.kind === 'source_url'
                                ? 'URL'
                                : vi
                                  ? 'Thực thể'
                                  : 'Entity'
                      return (
                        <span
                          key={`${anc.kind}-${anc.normalized}-${aIdx}`}
                          className="inline-flex max-w-full items-center gap-1 px-2 py-0.5 text-[10.5px] font-medium"
                          style={{ background: bg, color: fg, borderRadius: 'var(--radius-sm)' }}
                          title={`${anc.source_context} <-> ${anc.target_context}`}
                        >
                          <span className="shrink-0 opacity-80">{kindLabel}:</span>
                          <span className="truncate font-mono">
                            {anc.kind === 'source_url' ? formatCompactUrl(anc.value) : anc.value}
                          </span>
                        </span>
                      )
                    })}
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>

        {/* 3.6 ACH Competing Hypotheses Matrix + Hybrid Evidence RAG Search */}
        <section className="grid grid-cols-1 gap-5 lg:grid-cols-12">
          {/* ACH Hypotheses Matrix */}
          <div className="surface-elevated flex flex-col overflow-hidden lg:col-span-7" style={{ borderRadius: 'var(--radius-lg)' }}>
            <div
              className="flex items-center justify-between gap-2 border-b px-4 py-2.5"
              style={{ borderColor: 'var(--color-hairline)' }}
            >
              <div className="flex min-w-0 items-center gap-2">
                <Scale className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--color-primary)' }} />
                <h3 className="truncate text-[12.5px] font-semibold" style={{ color: 'var(--color-ink)' }}>
                  {vi ? 'Ma trận Giả thuyết Cạnh tranh (ACH)' : 'Competing Hypotheses (ACH)'}
                </h3>
                <span
                  className="tabular-nums shrink-0 px-1.5 py-0.5 text-[10.5px] font-medium"
                  style={{
                    background: hypotheses.length > 0 ? 'var(--tint-primary-bg)' : 'var(--color-canvas-soft)',
                    color: hypotheses.length > 0 ? 'var(--tint-primary-fg)' : 'var(--color-muted)',
                    borderRadius: 'var(--radius-pill)',
                  }}
                >
                  {hypotheses.length}
                </span>
              </div>
              <button
                type="button"
                onClick={() => setNewHypoOpen((v) => !v)}
                disabled={!wsId}
                className="btn-secondary inline-flex h-7 shrink-0 items-center gap-1 whitespace-nowrap px-2.5 text-[11px] disabled:opacity-40"
              >
                <Plus className="h-3 w-3" />
                <span>{vi ? 'Thêm giả thuyết' : 'Add hypothesis'}</span>
              </button>
            </div>

            {newHypoOpen && (
              <form
                onSubmit={handleAddHypothesis}
                className="space-y-2 border-b p-3.5"
                style={{ borderColor: 'var(--color-hairline)', background: 'var(--color-canvas-soft)' }}
              >
                <input
                  value={newHypoStmt}
                  onChange={(e) => setNewHypoStmt(e.target.value)}
                  placeholder={vi ? 'VD: Công ty SALA có quan hệ đồng sở hữu hoặc người đại diện trùng với mục tiêu...' : 'Enter falsifiable hypothesis statement...'}
                  className="h-8 w-full border px-2.5 text-[12px] outline-none"
                  style={{
                    background: 'var(--color-surface-card)',
                    borderColor: 'var(--color-hairline)',
                    borderRadius: 'var(--radius-sm)',
                    color: 'var(--color-ink)',
                  }}
                  required
                />
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <select
                    value={newHypoStatus}
                    onChange={(e) => setNewHypoStatus(e.target.value as 'OPEN' | 'SUPPORTED' | 'REFUTED' | 'INCONCLUSIVE')}
                    className="h-8 border px-2 text-[11.5px] outline-none"
                    style={{
                      background: 'var(--color-surface-card)',
                      borderColor: 'var(--color-hairline)',
                      borderRadius: 'var(--radius-sm)',
                      color: 'var(--color-ink)',
                    }}
                  >
                    <option value="OPEN">OPEN</option>
                    <option value="SUPPORTED">SUPPORTED</option>
                    <option value="INCONCLUSIVE">INCONCLUSIVE</option>
                    <option value="REFUTED">REFUTED</option>
                  </select>
                  <div className="flex items-center gap-1.5">
                    <button type="button" onClick={() => setNewHypoOpen(false)} className="btn-secondary h-8 px-2.5 text-[11.5px]">
                      {vi ? 'Hủy' : 'Cancel'}
                    </button>
                    <button type="submit" disabled={savingHypo} className="btn-primary h-8 px-3 text-[11.5px] disabled:opacity-50">
                      {savingHypo ? '...' : vi ? 'Lưu giả thuyết' : 'Save'}
                    </button>
                  </div>
                </div>
              </form>
            )}

            <div className="max-h-[260px] divide-y overflow-y-auto px-4 py-1" style={{ borderColor: 'var(--color-hairline)' }}>
              {hypotheses.length === 0 ? (
                <div className="py-8 text-center text-[12px]" style={{ color: 'var(--color-muted)' }}>
                  {vi
                    ? 'Chưa có giả thuyết ACH. Thêm giả thuyết hoặc để Agent đối chiếu bằng chứng ủng hộ/phản bác.'
                    : 'No ACH hypotheses yet. Add one or ask the Agent to weigh evidence.'}
                </div>
              ) : (
                hypotheses.map((h) => {
                  const stColors =
                    h.status === 'SUPPORTED'
                      ? { bg: 'var(--tint-success-bg)', fg: 'var(--tint-success-fg)' }
                      : h.status === 'REFUTED'
                        ? { bg: 'var(--tint-error-bg)', fg: 'var(--tint-error-fg)' }
                        : h.status === 'INCONCLUSIVE'
                          ? { bg: 'var(--tint-warn-bg)', fg: 'var(--tint-warn-fg)' }
                          : { bg: 'var(--tint-info-bg)', fg: 'var(--tint-info-fg)' }
                  return (
                    <div key={h.id} className="space-y-2 py-3" style={{ borderColor: 'var(--color-hairline)' }}>
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span
                              className="px-1.5 py-0.5 font-mono text-[10px] font-semibold"
                              style={{ background: stColors.bg, color: stColors.fg, borderRadius: 'var(--radius-xs)' }}
                            >
                              {h.status}
                            </span>
                            <span className="tabular-nums font-mono text-[10.5px]" style={{ color: 'var(--color-muted)' }}>
                              {Math.round((h.confidence || 0.5) * 100)}%
                            </span>
                          </div>
                          <p className="mt-1 text-[12.5px] font-medium leading-snug" style={{ color: 'var(--color-ink)' }}>
                            {h.statement}
                          </p>
                        </div>
                        <div className="flex shrink-0 items-center gap-1">
                          <button
                            type="button"
                            onClick={() =>
                              copyText(
                                `Hãy kiểm chứng giả thuyết ACH [${h.id}] trong workspace ${wsId}: "${h.statement}". Thu thập thêm chứng cứ công khai ủng hộ (+), phản bác (-) hoặc lỗ hổng cần xác minh (?), rồi cập nhật qua dupin_manage_hypotheses.`,
                                vi ? 'Đã copy Prompt kiểm chứng ACH cho Agent' : 'Copied verification prompt',
                              )
                            }
                            className="p-1"
                            style={{ color: 'var(--color-primary)' }}
                            title={vi ? 'Copy Prompt kiểm chứng cho Agent' : 'Copy Agent verification prompt'}
                          >
                            <ClipboardCopy className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            onClick={() => handleDeleteHypothesis(h.id)}
                            className="p-1"
                            style={{ color: 'var(--color-muted)' }}
                            title={vi ? 'Xóa giả thuyết' : 'Delete hypothesis'}
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </div>
                      <div className="flex flex-wrap items-center gap-1.5 text-[10.5px]">
                        <span
                          className="whitespace-nowrap px-2 py-0.5 font-medium"
                          style={{ background: 'var(--tint-success-bg)', color: 'var(--tint-success-fg)', borderRadius: 'var(--radius-xs)' }}
                        >
                          + {h.supporting.length} {vi ? 'ủng hộ' : 'for'}
                        </span>
                        <span
                          className="whitespace-nowrap px-2 py-0.5 font-medium"
                          style={{ background: 'var(--tint-error-bg)', color: 'var(--tint-error-fg)', borderRadius: 'var(--radius-xs)' }}
                        >
                          - {h.contradicting.length} {vi ? 'phản bác' : 'against'}
                        </span>
                        <span
                          className="whitespace-nowrap px-2 py-0.5 font-medium"
                          style={{ background: 'var(--tint-warn-bg)', color: 'var(--tint-warn-fg)', borderRadius: 'var(--radius-xs)' }}
                        >
                          ? {h.gaps.length} {vi ? 'lỗ hổng' : 'gaps'}
                        </span>
                      </div>
                    </div>
                  )
                })
              )}
            </div>
          </div>

          {/* Local Evidence Hybrid RAG Quick Search */}
          <div className="surface-elevated flex flex-col overflow-hidden lg:col-span-5" style={{ borderRadius: 'var(--radius-lg)' }}>
            <div
              className="flex items-center justify-between gap-2 border-b px-4 py-2.5"
              style={{ borderColor: 'var(--color-hairline)' }}
            >
              <div className="flex items-center gap-2">
                <BookOpen className="h-3.5 w-3.5" style={{ color: 'var(--color-primary)' }} />
                <h3 className="text-[12.5px] font-semibold" style={{ color: 'var(--color-ink)' }}>
                  {vi ? 'Tra cứu kho tài liệu cục bộ (RAG)' : 'Local Evidence RAG Search'}
                </h3>
              </div>
              <span className="font-mono text-[10.5px]" style={{ color: 'var(--color-muted)' }}>
                FTS5
              </span>
            </div>

            <form
              onSubmit={handleSearchRag}
              className="flex items-center gap-2 border-b px-3.5 py-2.5"
              style={{ borderColor: 'var(--color-hairline)', background: 'var(--color-canvas-soft)' }}
            >
              <div
                className="flex min-w-0 flex-1 items-center gap-2 border px-2.5 py-1"
                style={{
                  background: 'var(--color-surface-card)',
                  borderColor: 'var(--color-hairline)',
                  borderRadius: 'var(--radius-sm)',
                }}
              >
                <Search className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--color-muted)' }} />
                <input
                  value={ragQuery}
                  onChange={(e) => setRagQuery(e.target.value)}
                  placeholder={vi ? 'Tìm từ khóa trong toàn bộ PDF/XLSX/OCR đã đọc...' : 'Search across all cached PDF/XLSX/OCR...'}
                  className="w-full bg-transparent text-[11.5px] outline-none"
                  style={{ color: 'var(--color-ink)' }}
                />
              </div>
              <button
                type="submit"
                disabled={ragSearching || ragQuery.trim().length < 2}
                className="btn-primary h-7 px-3 text-[11px] disabled:opacity-40"
              >
                {ragSearching ? '...' : vi ? 'Tìm' : 'Search'}
              </button>
            </form>

            <div className="max-h-[220px] divide-y overflow-y-auto px-4 py-1" style={{ borderColor: 'var(--color-hairline)' }}>
              {ragHits.length === 0 ? (
                <div className="py-8 text-center text-[12px]" style={{ color: 'var(--color-muted)' }}>
                  {ragSearched
                    ? vi
                      ? 'Không tìm thấy đoạn trích khớp trong kho tài liệu cục bộ.'
                      : 'No matching excerpts in local cache.'
                    : vi
                      ? 'Tìm tức thì (<100ms) toàn bộ PDF, Excel và văn bản OCR đã tải trước đó (hỗ trợ tiếng Việt có/không dấu).'
                      : 'Instant offline search across cached PDF, Excel & OCR records.'}
                </div>
              ) : (
                ragHits.map((hit, idx) => {
                  const ext = safeExternalUrl(hit.source_url)
                  return (
                    <div key={`${hit.content_sha256}-${idx}`} className="py-2.5" style={{ borderColor: 'var(--color-hairline)' }}>
                      <div className="flex items-center justify-between gap-2">
                        <span
                          className="truncate text-[12px] font-medium"
                          style={{ color: 'var(--color-ink)' }}
                          title={hit.header_hint || hit.source_url}
                        >
                          {cleanPreviewText(hit.header_hint) || formatCompactUrl(hit.source_url)}
                        </span>
                        <span
                          className="shrink-0 whitespace-nowrap px-1.5 py-0.5 font-mono text-[9.5px]"
                          style={{
                            background: 'var(--color-canvas-soft)',
                            color: 'var(--color-muted)',
                            borderRadius: 'var(--radius-xs)',
                          }}
                        >
                          {formatDocTypeLabel(hit.doc_type)} · {vi ? `tr.${hit.page}` : `p.${hit.page}`} · {hit.score}
                        </span>
                      </div>
                      <p className="mt-1 line-clamp-2 text-[11px] leading-relaxed" style={{ color: 'var(--color-body)' }}>
                        {cleanPreviewText(hit.excerpt || hit.context)}
                      </p>
                      {ext && (
                        <a
                          href={ext}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="mt-1 inline-flex items-center gap-1 whitespace-nowrap font-mono text-[10px] hover:underline"
                          style={{ color: 'var(--color-primary)' }}
                        >
                          <span>{formatHostname(ext)}</span>
                          <ExternalLink className="h-2.5 w-2.5 shrink-0" />
                        </a>
                      )}
                    </div>
                  )
                })
              )}
            </div>
          </div>
        </section>

        {/* 4. Bottom 3-Panel Strip: Saved PDFs + Recent Reports + MCP Activity */}
        <section className="grid grid-cols-1 gap-5 lg:grid-cols-12">
          {/* Saved PDF Exports */}
          <div className="surface-elevated flex flex-col overflow-hidden lg:col-span-4" style={{ borderRadius: 'var(--radius-lg)' }}>
            <div className="flex items-center justify-between border-b px-4 py-2.5" style={{ borderColor: 'var(--color-hairline)' }}>
              <h3 className="text-[12.5px] font-semibold" style={{ color: 'var(--color-ink)' }}>
                {vi ? 'Kho PDF đã xuất' : 'Saved PDFs'}
              </h3>
              <button
                onClick={() => triggerExport('ai-pdf')}
                disabled={!wsId || Boolean(exportingKind)}
                className="shrink-0 whitespace-nowrap text-[11px] font-medium hover:underline disabled:opacity-40"
                style={{ color: 'var(--color-primary)' }}
              >
                {vi ? '+ Xuất mới' : '+ New PDF'}
              </button>
            </div>
            <div className="max-h-[240px] divide-y overflow-y-auto px-4 py-1" style={{ borderColor: 'var(--color-hairline)' }}>
              {savedExports.length === 0 ? (
                <div className="py-6 text-center text-[12px]" style={{ color: 'var(--color-muted)' }}>
                  {vi ? 'Chưa có file PDF nào được lưu.' : 'No saved PDFs yet.'}
                </div>
              ) : (
                savedExports.slice(0, 6).map((f) => (
                  <div key={f.filename} className="flex items-center justify-between gap-2 py-2.5" style={{ borderColor: 'var(--color-hairline)' }}>
                    <div className="min-w-0">
                      <div className="flex items-center gap-1.5">
                        <span className="truncate text-[12px] font-medium" style={{ color: 'var(--color-ink)' }} title={f.filename}>
                          {f.filename.replace(/^Ho_So_Chuyen_An_/, '').replace(/\.pdf$/i, '')}
                        </span>
                        {f.matched && (
                          <span
                            className="shrink-0 px-1.5 py-0.5 text-[9.5px] font-medium"
                            style={{ background: 'var(--tint-success-bg)', color: 'var(--tint-success-fg)', borderRadius: 'var(--radius-xs)' }}
                          >
                            {vi ? 'Hồ sơ này' : 'Match'}
                          </span>
                        )}
                      </div>
                      <div className="tabular-nums mt-0.5 font-mono text-[10.5px]" style={{ color: 'var(--color-muted)' }}>
                        {Math.max(1, Math.round(f.size_bytes / 1024))} KB · {formatRelativeTime(f.modified_at, lang)}
                      </div>
                    </div>
                    <div className="flex shrink-0 items-center gap-1">
                      <button
                        onClick={() => setPreviewPdf(f)}
                        className="btn-secondary inline-flex h-7 items-center gap-1 px-2 text-[11px]"
                        title={vi ? 'Xem trực tiếp PDF' : 'Preview PDF'}
                      >
                        <Eye className="h-3 w-3" />
                        <span>{vi ? 'Xem' : 'View'}</span>
                      </button>
                      <a
                        href={f.download_url}
                        className="btn-secondary grid h-7 w-7 place-items-center"
                        title={vi ? 'Tải xuống PDF' : 'Download PDF'}
                      >
                        <Download className="h-3 w-3" />
                      </a>
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>

          {/* Recent Reports */}
          <div className="surface-elevated flex flex-col overflow-hidden lg:col-span-4" style={{ borderRadius: 'var(--radius-lg)' }}>
            <div className="flex items-center justify-between border-b px-4 py-2.5" style={{ borderColor: 'var(--color-hairline)' }}>
              <h3 className="text-[12.5px] font-semibold" style={{ color: 'var(--color-ink)' }}>
                {vi ? 'Báo cáo gần đây' : 'Recent reports'}
              </h3>
              <button
                onClick={onSwitchToChat}
                className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap text-[11px] font-medium hover:underline"
                style={{ color: 'var(--color-primary)' }}
              >
                <span>{vi ? 'Xem toàn văn' : 'Open logs'}</span>
                <ArrowRight className="h-3 w-3 shrink-0" />
              </button>
            </div>
            <div className="max-h-[240px] divide-y overflow-y-auto px-4 py-1" style={{ borderColor: 'var(--color-hairline)' }}>
              {recentReports.length === 0 ? (
                <div className="py-6 text-center text-[12px]" style={{ color: 'var(--color-muted)' }}>
                  {vi ? 'Chưa có báo cáo nào được đồng bộ.' : 'No reports synced yet.'}
                </div>
              ) : (
                recentReports.map((m, idx) => {
                  const srcs = m.payload?.discovered_sources || m.payload?.sources || []
                  return (
                    <div key={m.id || idx} className="py-2.5" style={{ borderColor: 'var(--color-hairline)' }}>
                      <div className="flex items-center justify-between font-mono text-[10.5px]" style={{ color: 'var(--color-muted)' }}>
                        <span>
                          {srcs.length} {vi ? 'nguồn' : 'sources'}
                        </span>
                        <span>{m.created_at ? new Date(m.created_at).toLocaleDateString(vi ? 'vi-VN' : 'en-US') : ''}</span>
                      </div>
                      <p className="mt-1 line-clamp-2 text-[12px] leading-relaxed" style={{ color: 'var(--color-body)' }}>
                        {cleanPreviewText(m.content)}
                      </p>
                    </div>
                  )
                })
              )}
            </div>
          </div>

          {/* MCP Activity Feed */}
          <div className="surface-elevated flex flex-col overflow-hidden lg:col-span-4" style={{ borderRadius: 'var(--radius-lg)' }}>
            <div className="flex items-center justify-between border-b px-4 py-2.5" style={{ borderColor: 'var(--color-hairline)' }}>
              <h3 className="text-[12.5px] font-semibold" style={{ color: 'var(--color-ink)' }}>
                {vi ? 'Lịch sử gọi MCP' : 'MCP activity'}
              </h3>
              <span className="font-mono text-[10.5px]" style={{ color: 'var(--color-muted)' }}>
                /api/mcp
              </span>
            </div>
            <div className="max-h-[240px] overflow-y-auto">
              {mcpEvents.length === 0 ? (
                <div className="p-4 text-[12px]" style={{ color: 'var(--color-muted)' }}>
                  {vi ? 'Chưa có lệnh MCP mới từ khi bật server.' : 'No new MCP calls since server startup.'}
                </div>
              ) : (
                <div className="divide-y" style={{ borderColor: 'var(--color-hairline)' }}>
                  {mcpEvents.slice(0, 10).map((ev) => (
                    <div key={ev.id} className="flex items-center justify-between gap-2 px-4 py-2 text-[11px]" style={{ borderColor: 'var(--color-hairline)' }}>
                      <div className="flex min-w-0 items-center gap-2">
                        <span
                          className="shrink-0 font-mono text-[10px] font-semibold"
                          style={{ color: ev.ok ? 'var(--color-semantic-success)' : 'var(--color-semantic-error)' }}
                        >
                          {ev.ok ? 'OK' : 'ERR'}
                        </span>
                        <span className="truncate font-mono font-medium" style={{ color: 'var(--color-ink)' }}>
                          {ev.tool}
                        </span>
                      </div>
                      <span className="tabular-nums shrink-0 font-mono text-[10.5px]" style={{ color: 'var(--color-muted)' }}>
                        {ev.elapsed_ms}ms · {formatRelativeTime(ev.timestamp, lang)}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </section>
      </div>

      {/* Built-in PDF Preview Modal */}
      {previewPdf && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
          style={{ background: 'var(--color-backdrop)' }}
          onClick={() => setPreviewPdf(null)}
        >
          <div
            className="surface-popover agy-dropdown-in flex h-[88vh] w-[94vw] max-w-5xl flex-col overflow-hidden"
            style={{ borderRadius: 'var(--radius-xl)' }}
            onClick={(e) => e.stopPropagation()}
          >
            <div
              className="flex shrink-0 items-center justify-between gap-3 border-b px-5 py-3"
              style={{ borderColor: 'var(--color-hairline)' }}
            >
              <div className="flex min-w-0 items-center gap-2">
                <FileSpreadsheet className="h-4 w-4 shrink-0" style={{ color: 'var(--color-primary)' }} />
                <span className="truncate text-[13px] font-semibold" style={{ color: 'var(--color-ink)' }}>
                  {previewPdf.filename}
                </span>
              </div>
              <div className="flex shrink-0 items-center gap-2">
                <a
                  href={previewPdf.view_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="btn-secondary inline-flex h-7 items-center gap-1 px-2.5 text-[11.5px]"
                >
                  <ExternalLink className="h-3 w-3" />
                  <span>{vi ? 'Mở tab mới' : 'New tab'}</span>
                </a>
                <a href={previewPdf.download_url} className="btn-primary inline-flex h-7 items-center gap-1 px-2.5 text-[11.5px]">
                  <Download className="h-3 w-3" />
                  <span>{vi ? 'Tải PDF' : 'Download'}</span>
                </a>
                <button
                  onClick={() => setPreviewPdf(null)}
                  className="agy-menu-item p-1"
                  style={{ color: 'var(--color-muted)', borderRadius: 'var(--radius-xs)' }}
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
            </div>
            <iframe
              src={previewPdf.view_url}
              title={previewPdf.filename}
              className="h-full w-full flex-1 border-0"
              style={{ background: 'var(--color-canvas)' }}
            />
          </div>
        </div>
      )}

      {/* Source Hygiene & Live Link Audit Modal */}
      {sourcesModalOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
          style={{ background: 'var(--color-backdrop)' }}
          onClick={() => setSourcesModalOpen(false)}
        >
          <div
            className="surface-popover agy-dropdown-in flex max-h-[85vh] w-[94vw] max-w-4xl flex-col overflow-hidden"
            style={{ borderRadius: 'var(--radius-xl)' }}
            onClick={(e) => e.stopPropagation()}
          >
            <div
              className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b px-5 py-3.5"
              style={{ borderColor: 'var(--color-hairline)' }}
            >
              <div className="flex min-w-0 items-center gap-2.5">
                <Globe className="h-4 w-4 shrink-0" style={{ color: 'var(--color-primary)' }} />
                <h3 className="truncate text-[14px] font-semibold" style={{ color: 'var(--color-ink)' }}>
                  {vi ? `Danh mục Nguồn đối chiếu (${auditedSources.length})` : `Source Registry (${auditedSources.length})`}
                </h3>
              </div>

              <div className="flex shrink-0 flex-wrap items-center gap-2">
                {badSourceUrls.length > 0 && (
                  <button
                    type="button"
                    disabled={pruningSources}
                    onClick={() => handlePruneSources(badSourceUrls)}
                    className="btn-secondary h-8 px-2.5 text-[11.5px] disabled:opacity-45"
                    style={{
                      background: 'var(--tint-error-bg)',
                      color: 'var(--tint-error-fg)',
                      borderColor: 'transparent',
                    }}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    <span>{vi ? `Dọn ${badSourceUrls.length} link hỏng/rác` : `Prune ${badSourceUrls.length} dead`}</span>
                  </button>
                )}
                <button
                  type="button"
                  disabled={checkingLiveSources || loadingSources}
                  onClick={handleCheckLiveSources}
                  className="btn-primary h-8 px-3 text-[11.5px] disabled:opacity-45"
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${checkingLiveSources ? 'animate-spin' : ''}`} />
                  <span>{checkingLiveSources ? (vi ? 'Đang kiểm tra...' : 'Probing...') : vi ? 'Kiểm tra link sống' : 'Check live URLs'}</span>
                </button>
                <button
                  onClick={() => setSourcesModalOpen(false)}
                  className="agy-menu-item p-1"
                  style={{ color: 'var(--color-muted)', borderRadius: 'var(--radius-xs)' }}
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
            </div>

            {/* Authority & Health Filter Bar */}
            <div
              className="flex shrink-0 flex-wrap items-center gap-1.5 border-b px-5 py-2.5"
              style={{ borderColor: 'var(--color-hairline)', background: 'var(--color-canvas-soft)' }}
            >
              {(
                [
                  ['ALL', vi ? `Tất cả (${auditedSources.length})` : `All (${auditedSources.length})`],
                  ['official', vi ? 'Chính thống (.gov/.edu)' : 'Official'],
                  ['press', vi ? 'Báo chí & Học thuật' : 'Press & Journals'],
                  ['aggregator', vi ? 'Tổng hợp / Cần lưu ý' : 'Aggregators / Noisy'],
                  ['problem', vi ? 'Hỏng / Bị chặn' : 'Dead / Blocked'],
                ] as const
              ).map(([fk, lbl]) => {
                const active = sourceTierFilter === fk
                return (
                  <button
                    key={fk}
                    type="button"
                    onClick={() => setSourceTierFilter(fk)}
                    className="shrink-0 whitespace-nowrap px-2.5 py-1 text-[11px] font-medium transition-colors"
                    style={{
                      background: active ? 'var(--color-surface-card)' : 'transparent',
                      color: active ? 'var(--color-ink)' : 'var(--color-muted)',
                      borderRadius: 'var(--radius-sm)',
                    }}
                  >
                    {lbl}
                  </button>
                )
              })}
            </div>

            {/* Audited Source List */}
            <div className="min-h-0 flex-1 divide-y overflow-y-auto px-5 py-1" style={{ borderColor: 'var(--color-hairline)' }}>
              {loadingSources ? (
                <div className="py-12 text-center text-[12.5px]" style={{ color: 'var(--color-muted)' }}>
                  {vi ? 'Đang phân loại nguồn đối chiếu...' : 'Classifying workspace sources...'}
                </div>
              ) : filteredAuditedSources.length === 0 ? (
                <div className="py-12 text-center text-[12.5px]" style={{ color: 'var(--color-muted)' }}>
                  {vi ? 'Không có nguồn nào trong nhóm lọc này.' : 'No sources match this filter.'}
                </div>
              ) : (
                filteredAuditedSources.map((s) => {
                  const tierStyle =
                    s.tier === 'official'
                      ? { bg: 'var(--tint-success-bg)', fg: 'var(--tint-success-fg)', lbl: vi ? 'Chính thống' : 'Official' }
                      : s.tier === 'press'
                        ? { bg: 'var(--tint-info-bg)', fg: 'var(--tint-info-fg)', lbl: vi ? 'Báo chí' : 'Press' }
                        : s.tier === 'aggregator'
                          ? { bg: 'var(--tint-warn-bg)', fg: 'var(--tint-warn-fg)', lbl: vi ? 'Tổng hợp / Trình tự động' : 'Aggregator' }
                          : s.tier === 'junk'
                            ? { bg: 'var(--tint-error-bg)', fg: 'var(--tint-error-fg)', lbl: vi ? 'Link rác' : 'Junk' }
                            : { bg: 'var(--color-canvas-soft)', fg: 'var(--color-muted)', lbl: vi ? 'Web chung' : 'Web' }
                  const healthStyle =
                    s.live_status === 'alive'
                      ? { bg: 'var(--tint-success-bg)', fg: 'var(--tint-success-fg)', lbl: `${s.http_status || 200} OK` }
                      : s.live_status === 'bot_blocked'
                        ? { bg: 'var(--tint-warn-bg)', fg: 'var(--tint-warn-fg)', lbl: vi ? `Chặn bot (${s.http_status || 203})` : `Blocked (${s.http_status || 203})` }
                        : s.live_status === 'dead'
                          ? { bg: 'var(--tint-error-bg)', fg: 'var(--tint-error-fg)', lbl: vi ? `Hỏng (${s.http_status || 'ERR'})` : `Dead (${s.http_status || 'ERR'})` }
                          : null
                  return (
                    <div key={s.key} className="flex flex-col justify-between gap-2 py-3 sm:flex-row sm:items-center" style={{ borderColor: 'var(--color-hairline)' }}>
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span
                            className="shrink-0 whitespace-nowrap px-1.5 py-0.5 text-[10px] font-medium"
                            style={{ background: tierStyle.bg, color: tierStyle.fg, borderRadius: 'var(--radius-xs)' }}
                          >
                            {tierStyle.lbl}
                          </span>
                          {healthStyle && (
                            <span
                              className="shrink-0 whitespace-nowrap px-1.5 py-0.5 font-mono text-[10px] font-medium"
                              style={{ background: healthStyle.bg, color: healthStyle.fg, borderRadius: 'var(--radius-xs)' }}
                            >
                              {healthStyle.lbl}
                            </span>
                          )}
                          <span className="truncate text-[12.5px] font-medium" style={{ color: 'var(--color-ink)' }}>
                            {s.page_title || s.labels[0] || s.hostname}
                          </span>
                        </div>
                        <div className="mt-1 flex flex-wrap items-center gap-2 font-mono text-[10.5px]" style={{ color: 'var(--color-muted)' }}>
                          <span className="truncate" title={s.url}>
                            {formatCompactUrl(s.url)}
                          </span>
                          <span>· {s.origins.join(', ')}</span>
                        </div>
                      </div>

                      <div className="flex shrink-0 items-center gap-1.5">
                        {s.snapshot_view_url ? (
                          <a
                            href={s.snapshot_view_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="btn-secondary h-7 px-2 text-[11px]"
                            style={{ background: 'var(--tint-success-bg)', color: 'var(--tint-success-fg)', borderColor: 'transparent' }}
                          >
                            <Lock className="h-3 w-3" />
                            <span>{vi ? 'Đọc bản lưu' : 'Cached copy'}</span>
                          </a>
                        ) : (
                          s.tier !== 'junk' && (
                            <button
                              type="button"
                              onClick={async () => {
                                await handleArchiveSource(s.url, s.labels[0] || s.hostname)
                                if (wsId) {
                                  const ref = await api.auditWorkspaceSources(wsId, false)
                                  setAuditedSources(ref.sources || [])
                                }
                              }}
                              disabled={archivingUrl === s.url}
                              className="btn-secondary h-7 px-2 text-[11px] disabled:opacity-45"
                            >
                              <Lock className="h-3 w-3" />
                              <span>{archivingUrl === s.url ? '...' : vi ? 'Lưu SHA-256' : 'Archive'}</span>
                            </button>
                          )
                        )}
                        <a
                          href={s.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="btn-secondary h-7 w-7 p-0"
                          title={vi ? 'Mở trang gốc' : 'Open origin'}
                        >
                          <ExternalLink className="h-3 w-3" />
                        </a>
                        <button
                          type="button"
                          disabled={pruningSources}
                          onClick={() => handlePruneSources([s.url])}
                          className="btn-secondary h-7 w-7 p-0 disabled:opacity-45"
                          title={vi ? 'Gỡ URL này khỏi chuyên án' : 'Remove URL from workspace'}
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      </div>
                    </div>
                  )
                })
              )}
            </div>
          </div>
        </div>
      )}

      {/* Full-Screen Interactive Graph Studio Modal */}
      {fullGraphOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/55 p-3 sm:p-5 backdrop-blur-sm"
          onClick={() => setFullGraphOpen(false)}
        >
          <div
            className="surface-elevated flex h-[88vh] w-[95vw] max-w-[1600px] flex-col overflow-hidden"
            style={{
              borderRadius: 'var(--radius-xl)',
              background: 'var(--color-surface-card)',
              border: '1px solid var(--color-hairline)',
              boxShadow: '0 24px 64px oklch(0 0 0 / 0.28)',
            }}
            onClick={(e) => e.stopPropagation()}
          >
            {/* Studio Header */}
            <div
              className="flex flex-wrap items-center justify-between gap-2.5 border-b px-4 py-3"
              style={{ borderColor: 'var(--color-hairline)', background: 'var(--color-canvas-soft)' }}
            >
              <div className="flex min-w-0 items-center gap-2.5">
                <div
                  className="grid h-8 w-8 shrink-0 place-items-center"
                  style={{ background: 'var(--tint-primary-bg)', color: 'var(--tint-primary-fg)', borderRadius: 'var(--radius-md)' }}
                >
                  <Network className="h-4 w-4" />
                </div>
                <div className="min-w-0">
                  <h3 className="truncate text-[14px] font-semibold" style={{ color: 'var(--color-ink)' }}>
                    {vi ? 'Không gian Đồ thị Thông minh · Graph Studio' : 'Interactive Graph Studio'}
                  </h3>
                  <div className="tabular-nums font-mono text-[11px]" style={{ color: 'var(--color-muted)' }}>
                    {displayedNodes.length} {vi ? 'thực thể' : 'entities'} · {displayedEdges.length} {vi ? 'cạnh' : 'edges'} ·{' '}
                    {graphIntel?.communities?.length || 0} {vi ? 'cụm' : 'clusters'} ·{' '}
                    {graphIntel?.predicted_hidden_links?.length || 0} {vi ? 'dự đoán ẩn' : 'predicted'}
                  </div>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-1.5">
                <div
                  className="flex shrink-0 items-center gap-0.5 p-0.5 text-[11px]"
                  style={{ background: 'var(--color-surface-card)', border: '1px solid var(--color-hairline)', borderRadius: 'var(--radius-sm)' }}
                >
                  <button
                    type="button"
                    onClick={() => setGraphScope('workspace')}
                    className="shrink-0 whitespace-nowrap px-2.5 py-1 font-medium transition-colors"
                    style={{
                      background: graphScope === 'workspace' ? 'var(--tint-primary-bg)' : 'transparent',
                      color: graphScope === 'workspace' ? 'var(--tint-primary-fg)' : 'var(--color-muted)',
                      borderRadius: 'var(--radius-xs)',
                    }}
                  >
                    {vi ? 'Chuyên án này' : 'Workspace'}
                  </button>
                  <button
                    type="button"
                    onClick={() => setGraphScope('global')}
                    className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap px-2.5 py-1 font-medium transition-colors"
                    style={{
                      background: graphScope === 'global' ? 'var(--tint-primary-bg)' : 'transparent',
                      color: graphScope === 'global' ? 'var(--tint-primary-fg)' : 'var(--color-muted)',
                      borderRadius: 'var(--radius-xs)',
                    }}
                  >
                    {loadingGlobalGraph && <Loader2 className="h-3 w-3 animate-spin" />}
                    <span>{vi ? 'Toàn bộ CSDL' : 'Global DB'}</span>
                  </button>
                </div>

                <button
                  type="button"
                  onClick={() => setShowPredictions((v) => !v)}
                  className="btn-secondary h-8 px-2.5 text-[11.5px]"
                  style={{
                    background: showPredictions ? 'var(--tint-purple-bg)' : undefined,
                    color: showPredictions ? 'var(--tint-purple-fg)' : undefined,
                    borderColor: showPredictions ? 'transparent' : undefined,
                  }}
                >
                  <Sparkles className="h-3.5 w-3.5 shrink-0" />
                  <span>
                    {vi ? 'Dự đoán ẩn' : 'Predicted'} ({graphIntel?.predicted_hidden_links?.length || 0})
                  </span>
                </button>

                <button
                  type="button"
                  onClick={() => setColorByCommunity((v) => !v)}
                  className="btn-secondary h-8 px-2.5 text-[11.5px]"
                  style={{
                    background: colorByCommunity ? 'var(--tint-primary-bg)' : undefined,
                    color: colorByCommunity ? 'var(--tint-primary-fg)' : undefined,
                    borderColor: colorByCommunity ? 'transparent' : undefined,
                  }}
                >
                  <Network className="h-3.5 w-3.5 shrink-0" />
                  <span>
                    {vi ? 'Theo cụm' : 'Clusters'} ({graphIntel?.communities?.length || 0})
                  </span>
                </button>

                <button
                  type="button"
                  onClick={handleCopyGraphIntelMcpPrompt}
                  disabled={!wsId}
                  className="btn-primary h-8 px-3 text-[11.5px] disabled:opacity-45"
                >
                  <ClipboardCopy className="h-3.5 w-3.5 shrink-0" />
                  <span>{vi ? 'Copy lệnh MCP đồ thị' : 'Copy Graph MCP prompt'}</span>
                </button>

                <button
                  type="button"
                  onClick={() => setFullGraphOpen(false)}
                  className="btn-secondary h-8 w-8 p-0"
                  title={vi ? 'Đóng Studio' : 'Close Studio'}
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
            </div>

            {/* Studio Main Body */}
            <div
              className="grid min-h-0 flex-1 grid-cols-1 lg:grid-cols-[1fr_360px]"
              style={{ background: 'var(--color-surface-card)' }}
            >
              {/* Interactive Canvas */}
              <div className="flex min-h-0 flex-col p-3" style={{ background: 'var(--color-surface-card)' }}>
                <InteractiveGraph
                  lang={lang}
                  nodes={displayedNodes}
                  edges={displayedEdges}
                  maxNodes={90}
                  heightClass="h-full min-h-[460px]"
                  selectedNodeId={selectedNodeId}
                  selectedEdgeId={selectedEdgeId}
                  selectedPredictionKey={selectedPrediction?.pair_key || null}
                  highlightedNodeIds={highlightedNodeIds}
                  highlightedEdgeKeys={highlightedEdgeKeys}
                  predictedLinks={graphIntel?.predicted_hidden_links || []}
                  showPredictions={showPredictions}
                  communityMap={graphIntel?.node_community_map || {}}
                  colorByCommunity={colorByCommunity}
                  onSelectNode={handleSelectNodeClean}
                  onSelectEdge={handleSelectEdgeClean}
                  onSelectPrediction={handleSelectPredictionClean}
                />
              </div>

              {/* Right 360px Intelligence Sidebar */}
              <div
                className="flex min-h-0 flex-col border-t lg:border-l lg:border-t-0"
                style={{ borderColor: 'var(--color-hairline)', background: 'var(--color-surface-card)' }}
              >
                <div className="flex items-center gap-1 border-b px-3 py-2" style={{ borderColor: 'var(--color-hairline)', background: 'var(--color-canvas-soft)' }}>
                  {(
                    [
                      ['inspector', vi ? 'Chi tiết' : 'Inspector'],
                      ['predictions', `${vi ? 'Dự đoán ẩn' : 'Predicted'} (${graphIntel?.predicted_hidden_links?.length || 0})`],
                      ['verify', `${vi ? 'Cần xác minh' : 'Verify'} (${graphIntel?.unverified_edges?.length || 0})`],
                    ] as const
                  ).map(([tabKey, tabLabel]) => {
                    const active = studioTab === tabKey
                    return (
                      <button
                        key={tabKey}
                        type="button"
                        onClick={() => setStudioTab(tabKey)}
                        className="shrink-0 whitespace-nowrap px-2.5 py-1 text-[11px] font-medium transition-colors"
                        style={{
                          background: active ? 'var(--color-surface-card)' : 'transparent',
                          color: active ? 'var(--color-ink)' : 'var(--color-muted)',
                          borderRadius: 'var(--radius-sm)',
                          boxShadow: active ? '0 1px 2px oklch(0 0 0 / 0.06)' : undefined,
                        }}
                      >
                        {tabLabel}
                      </button>
                    )
                  })}
                </div>

                <div className="min-h-0 flex-1 overflow-y-auto">
                  {studioTab === 'inspector' && renderGraphInspectorPanel()}

                  {studioTab === 'predictions' && (
                    <div className="divide-y" style={{ borderColor: 'var(--color-hairline)' }}>
                      {!graphIntel?.predicted_hidden_links?.length ? (
                        <div className="p-6 text-center text-[12px]" style={{ color: 'var(--color-muted)' }}>
                          {vi ? 'Chưa có gợi ý nối ẩn Adamic-Adar nào ở phạm vi hiện tại.' : 'No Adamic-Adar hidden links predicted yet.'}
                        </div>
                      ) : (
                        graphIntel.predicted_hidden_links.map((pred) => {
                          const active = selectedPrediction?.pair_key === pred.pair_key
                          const pct = Math.round((pred.predicted_probability || 0) * 100)
                          return (
                            <div
                              key={pred.pair_key}
                              className="space-y-2 p-3.5 transition-colors"
                              style={{
                                borderColor: 'var(--color-hairline)',
                                background: active ? 'var(--tint-purple-bg)' : undefined,
                              }}
                            >
                              <button
                                type="button"
                                onClick={() => handleSelectPredictionClean(pred)}
                                className="w-full text-left"
                              >
                                <div className="flex items-center justify-between gap-2">
                                  <span
                                    className="px-1.5 py-0.5 font-mono text-[10px] font-semibold"
                                    style={{ background: 'var(--tint-purple-bg)', color: 'var(--tint-purple-fg)', borderRadius: 'var(--radius-xs)' }}
                                  >
                                    {pct}% · AA {pred.adamic_adar_score}
                                  </span>
                                  <span className="text-[10.5px]" style={{ color: 'var(--color-muted)' }}>
                                    {pred.shared_bridges?.length || 0} {vi ? 'cầu nối' : 'bridges'}
                                  </span>
                                </div>
                                <div className="mt-1.5 text-[12.5px] font-semibold" style={{ color: 'var(--color-ink)' }}>
                                  {pred.source_label} ⟷ {pred.target_label}
                                </div>
                                {pred.shared_bridges && pred.shared_bridges.length > 0 && (
                                  <div className="mt-0.5 truncate text-[11px]" style={{ color: 'var(--color-muted)' }}>
                                    {vi ? 'Qua:' : 'Via:'} {pred.shared_bridges.join(', ')}
                                  </div>
                                )}
                              </button>

                              <div className="flex flex-wrap items-center gap-1.5">
                                <button
                                  type="button"
                                  onClick={() => handleCopyPredictionMcpPrompt(pred)}
                                  className="btn-primary h-7 px-2.5 text-[11px]"
                                >
                                  <ClipboardCopy className="h-3 w-3 shrink-0" />
                                  <span>{vi ? 'Copy lệnh MCP' : 'Copy MCP'}</span>
                                </button>
                                {graphScope === 'workspace' && wsId && (
                                  <button
                                    type="button"
                                    disabled={creatingHypothesisKey === pred.pair_key}
                                    onClick={() => handleCreateHypothesisFromPrediction(pred)}
                                    className="btn-secondary h-7 px-2 text-[11px] disabled:opacity-45"
                                  >
                                    <Plus className="h-3 w-3 shrink-0" />
                                    <span>{vi ? 'Giả thuyết' : 'Hypothesis'}</span>
                                  </button>
                                )}
                              </div>
                            </div>
                          )
                        })
                      )}
                    </div>
                  )}

                  {studioTab === 'verify' && (
                    <div className="divide-y" style={{ borderColor: 'var(--color-hairline)' }}>
                      {!graphIntel?.unverified_edges?.length ? (
                        <div className="p-6 text-center text-[12px]" style={{ color: 'var(--color-muted)' }}>
                          {vi ? 'Tất cả liên kết hiện tại đã được kiểm chứng.' : 'All current edges are verified.'}
                        </div>
                      ) : (
                        graphIntel.unverified_edges.map((u) => {
                          const matchEdge = displayedEdges.find((e) => e.id === u.edge_id)
                          const active = selectedEdgeId === u.edge_id
                          return (
                            <div
                              key={u.edge_id}
                              className="space-y-2 p-3.5"
                              style={{
                                borderColor: 'var(--color-hairline)',
                                background: active ? 'var(--tint-warn-bg)' : undefined,
                              }}
                            >
                              <button
                                type="button"
                                onClick={() => handleSelectEdgeClean(u.edge_id)}
                                className="w-full text-left"
                              >
                                <div className="flex items-center justify-between gap-2">
                                  <span
                                    className="px-1.5 py-0.5 font-mono text-[10px] font-semibold"
                                    style={{ background: 'var(--tint-warn-bg)', color: 'var(--tint-warn-fg)', borderRadius: 'var(--radius-xs)' }}
                                  >
                                    {u.status} · {Math.round((u.confidence || 0) * 100)}%
                                  </span>
                                </div>
                                <div className="mt-1.5 text-[12.5px] font-semibold" style={{ color: 'var(--color-ink)' }}>
                                  {u.source_label} → {u.target_label}
                                </div>
                                <div className="font-mono text-[10.5px]" style={{ color: 'var(--color-primary)' }}>
                                  {u.relation}
                                </div>
                                {u.evidence_quote && (
                                  <div className="mt-1 line-clamp-2 text-[11px]" style={{ color: 'var(--color-body)' }}>
                                    “{u.evidence_quote}”
                                  </div>
                                )}
                              </button>

                              {matchEdge && (
                                <div className="flex flex-wrap items-center gap-1.5">
                                  <button
                                    type="button"
                                    disabled={verifyingEdgeId === matchEdge.id}
                                    onClick={() => handleUpdateEdgeStatus(matchEdge, 'VERIFIED')}
                                    className="btn-primary h-7 px-2.5 text-[11px] disabled:opacity-45"
                                  >
                                    <CheckCircle2 className="h-3 w-3 shrink-0" />
                                    <span>{verifyingEdgeId === matchEdge.id ? '...' : vi ? 'Duyệt' : 'Approve'}</span>
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() => handleCopyEdgeMcpPrompt(matchEdge)}
                                    className="btn-secondary h-7 px-2 text-[11px]"
                                  >
                                    <ClipboardCopy className="h-3 w-3 shrink-0" />
                                    <span>{vi ? 'Copy lệnh MCP' : 'Copy MCP'}</span>
                                  </button>
                                </div>
                              )}
                            </div>
                          )
                        })
                      )}
                    </div>
                  )}
                </div>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
