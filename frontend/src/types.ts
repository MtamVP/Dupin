export type Lang = 'vi' | 'en'
export type ThemeMode = 'dark' | 'light'

export interface Workspace {
  id: string
  name: string
  description: string
  pinned?: boolean
  search_summary?: string
  last_active_at?: string
  created_at: string
}

export interface PdfExcerpt {
  page?: number
  sheet?: string
  row?: number
  matched_terms: string[]
  line: string
  context: string
}

export interface SourceItem {
  title: string
  url: string
  snippet: string
  match_score: number
  matched_clues?: string[]
  deep_inspected?: boolean
  doc_type?: string
  scanned_pdf?: boolean
  pdf_excerpts?: PdfExcerpt[]
}

export interface DorkItem {
  strategy: string
  query: string
}

export interface ReasoningStep {
  agent: string
  action: string
  detail: string
  timestamp?: string
}

export interface TimelineEvent {
  year: number
  date_label: string
  event: string
  source_url: string
  status: 'VERIFIED' | 'CANDIDATE' | 'CONFLICT'
}

export interface DisambiguationCard {
  title: string
  url: string
  reason: string
  suggested_negative: string
  snippet: string
}

export interface ParsedClues {
  target_name?: string
  birth_date?: string
  birth_year?: number | null
  organizations?: string[]
  locations?: string[]
  aliases?: string[]
  keywords?: string[]
  negative_keywords?: string[]
  related_people?: { name: string; relation: string }[]
}

export interface GatekeeperStats {
  total_inspected: number
  accepted: number
  rejected: number
  rejected_by_reason: Record<string, number>
}

export interface InvestigationBranchNode {
  branch_id: string
  parent_id?: string | null
  depth: number
  hypothesis_type: string
  label: string
  query?: string
  status: string
  score: number
  discovered_facts?: Record<string, unknown>
  evidence_urls?: string[]
  conflict_reason?: string
  children_ids?: string[]
}

export interface InvestigationTreeTelemetry {
  activated: boolean
  activation_reason: string
  total_branches: number
  backtracked_count: number
  pruned_count: number
  confirmed_expansions?: Array<{
    branch_id: string
    full_name: string
    birth_date?: string
    class_code?: string
    score: number
    corroborating_hits: number
  }>
  nodes: InvestigationBranchNode[]
}

export interface PipelineTelemetry {
  architecture: string
  gatekeeper?: GatekeeperStats
  layer_timings_ms?: Record<string, number>
  investigation_tree?: InvestigationTreeTelemetry
}

export interface AssistantPayload {
  blackboard_id?: string
  assistant_reply: string
  engine_mode?: string
  parsed_clues?: ParsedClues
  discovered_sources?: SourceItem[]
  sources?: SourceItem[]
  suggested_dorks?: DorkItem[]
  reasoning_steps?: ReasoningStep[]
  learned_negative_keywords?: string[]
  recommended_pivots?: Array<Record<string, unknown>>
  hidden_links?: Array<Record<string, unknown>>
  timeline_events?: TimelineEvent[]
  disambiguation_cards?: DisambiguationCard[]
  graph_stats?: { nodes: number; edges: number }
  pipeline_telemetry?: PipelineTelemetry
}

export interface ChatMessage {
  id?: string
  role: 'user' | 'assistant'
  content: string
  payload?: AssistantPayload & {
    image_preview_url?: string
    has_image?: boolean
  }
  created_at?: string
}

export interface DossierItem {
  id: string
  workspace_id: string
  category: string
  field_key: string
  field_value: string
  source_url: string
  note: string
  subject_name?: string
  subject_relation?: string
  updated_at: string
  already_exists?: boolean
}

export interface APIKeyItem {
  id: string
  name: string
  provider: 'gemini' | 'openai' | 'serper' | 'tavily' | 'github'
  masked_key: string
  encrypted?: boolean
  model: string
  enabled: boolean
  usage_count: number
  error_count: number
  status: 'ACTIVE' | 'COOLDOWN' | 'DISABLED'
  cooldown_remaining_sec: number
}

export interface LocalHostConfig {
  active_mode: 'auto' | 'gemini_pool' | 'ollama_local' | 'openai_pool' | 'metasearch_only' | 'local_only'
  ollama_base_url: string
  ollama_model: string
  searxng_url: string
}

export interface PluginInfo {
  id: string
  name: string
  version: string
  category: string
  description: string
  local_only: boolean
  enabled?: boolean
  consumes?: string[]
  produces?: string[]
  capabilities: string[]
  health: {
    ready: boolean
    detail: string
    engines?: string[]
  }
}

export interface EvidenceSnapshotItem {
  id: string
  workspace_id: string
  url_hash: string
  source_url: string
  canonical_url?: string
  content_sha256: string
  sha256_short: string
  mime_type: string
  title: string
  filename: string
  size_bytes: number
  captured_at: string
  view_url: string
}

export interface PipelineLayerSpec {
  layer: number
  code: string
  ring: string
  name: string
  module: string
  responsibilities: string[]
}

export interface PipelineArchitectureInfo {
  architecture: string
  layers: PipelineLayerSpec[]
  username_engine: {
    manifest: {
      valid: boolean
      total_sites: number
      verified_json_api_sites: number
      html_check_sites: number
      errors: string[]
    }
    circuit_breaker: {
      open_circuits: string[]
      open_count: number
    }
  }
}

export interface GeoPoint {
  lat: number
  lng: number
  label: string
}

export interface GraphFeatureClaim {
  category: string
  key: string
  value: unknown
  polarity: 'POSITIVE' | 'NEGATIVE'
  confidence: number
  source_url: string
  evidence_quote: string
}

export interface GraphNodeItem {
  id: string
  workspace_id: string
  type: string
  label: string
  normalized_label: string
  claims: GraphFeatureClaim[]
  confidence: number
}

export interface GraphEdgeItem {
  id: string
  workspace_id: string
  source_id: string
  target_id: string
  relation: string
  confidence: number
  status: string
  evidence_quote: string
  source_url: string
}

export interface GraphSnapshotData {
  workspace: Workspace
  nodes: GraphNodeItem[]
  edges: GraphEdgeItem[]
}

export interface McpActivityEvent {
  id: string
  timestamp: string
  tool: string
  workspace_id: string
  elapsed_ms: number
  ok: boolean
  summary: string
}

export interface SavedExportFile {
  filename: string
  size_bytes: number
  modified_at: string
  matched: boolean
  view_url: string
  download_url: string
}

export interface CrossLinkAnchor {
  kind: 'tax_id' | 'orcid' | 'email' | 'entity' | 'source_url' | string
  value: string
  normalized: string
  source_context: string
  target_context: string
}

export interface CrossWorkspaceLink {
  target_workspace_id: string
  target_workspace_name: string
  match_score: number
  match_count: number
  shared_anchors: CrossLinkAnchor[]
}

export interface GlobalGraphNode {
  id: string
  label: string
  type: string
  summary?: string
  workspace_id: string
  workspace_ids?: string[]
  workspace_names?: string[]
  confidence: number
  occurrence_count?: number
}

export interface GlobalGraphEdge {
  id: string
  workspace_id: string
  workspace_ids?: string[]
  source_id: string
  target_id: string
  relation: string
  confidence: number
  status: string
  evidence_quote: string
  source_url: string
}

export interface GlobalGraphData {
  total_nodes: number
  total_edges: number
  total_workspaces: number
  bridge_nodes_count: number
  nodes: GlobalGraphNode[]
  edges: GlobalGraphEdge[]
}

export interface ShortestPathStep {
  from_id: string
  from_label: string
  to_id: string
  to_label: string
  relation: string
  status: string
  confidence: number
  source_url?: string
  workspace_ids?: string[]
}

export interface ShortestPathChain {
  hops: number
  weight: number
  node_ids: string[]
  nodes: { id: string; label: string; type: string; workspace_names?: string[] }[]
  steps: ShortestPathStep[]
}

export interface HiddenPathResult {
  ok: boolean
  source: { id: string; label: string } | null
  target: { id: string; label: string } | null
  path_count: number
  paths: ShortestPathChain[]
  error?: string
}

export interface EvidenceSearchHit {
  content_sha256: string
  sha256_short: string
  doc_type: string
  source_url: string
  header_hint: string
  score: number
  matched_terms: string[]
  page: number
  excerpt: string
  context: string
  match_count_in_doc: number
}

export interface HypothesisItem {
  id: string
  workspace_id: string
  statement: string
  status: 'OPEN' | 'SUPPORTED' | 'REFUTED' | 'INCONCLUSIVE' | string
  supporting: string[]
  contradicting: string[]
  gaps: string[]
  confidence: number
  updated_at: string
}

export interface AuditedSourceItem {
  url: string
  key: string
  hostname: string
  tier: 'official' | 'press' | 'general' | 'aggregator' | 'junk' | string
  tier_rank: number
  tier_reason: string
  origins: string[]
  labels: string[]
  ref_count: number
  live_status: 'unchecked' | 'alive' | 'bot_blocked' | 'dead' | string
  http_status?: number | null
  page_title: string
  snapshot_view_url: string
  sha256_short: string
}

export interface WorkspaceSourcesAudit {
  workspace_id: string
  total: number
  checked_live: boolean
  counts_by_tier: Record<string, number>
  counts_by_health: Record<string, number>
  sources: AuditedSourceItem[]
}

export interface PredictedHiddenLink {
  source_id: string
  source_label: string
  target_id: string
  target_label: string
  pair_key: string
  adamic_adar_score: number
  jaccard_score: number
  predicted_probability: number
  shared_bridges: string[]
  suggested_search_queries: string[]
}

export interface GraphCommunityItem {
  community_id: number
  size: number
  hub_label: string
  members: { id: string; label: string; type: string }[]
}

export interface BridgeNodeItem {
  node_id: string
  label: string
  type: string
  betweenness_centrality: number
}

export interface UnverifiedEdgeLead {
  edge_id: string
  source_id: string
  source_label: string
  target_id: string
  target_label: string
  relation: string
  status: string
  confidence: number
  evidence_quote: string
  source_url: string
  suggested_search_query: string
}

export interface GraphIntelligenceData {
  ok: boolean
  workspace_id: string
  scope: 'workspace' | 'global' | string
  node_count: number
  edge_count: number
  predicted_hidden_links: PredictedHiddenLink[]
  communities: GraphCommunityItem[]
  node_community_map: Record<string, number>
  bridge_nodes: BridgeNodeItem[]
  unverified_edges: UnverifiedEdgeLead[]
  investigation_gaps: {
    low_degree_nodes: { id: string; label: string; type: string; degree: number }[]
    dossier_needs_verification: { id: string; field_key: string; field_value: string }[]
  }
  next_mcp_actions: {
    kind: string
    priority: string
    reason: string
    suggested_tool: string
    arguments: Record<string, unknown>
    followup_tool?: string
    edge_id?: string
  }[]
}

