import type {
  APIKeyItem,
  AssistantPayload,
  ChatMessage,
  CrossWorkspaceLink,
  DossierItem,
  EvidenceSearchHit,
  GeoPoint,
  GlobalGraphData,
  GraphEdgeItem,
  GraphIntelligenceData,
  GraphSnapshotData,
  HiddenPathResult,
  HypothesisItem,
  LocalHostConfig,
  McpActivityEvent,
  PipelineArchitectureInfo,
  PluginInfo,
  SavedExportFile,
  Workspace,
  EvidenceSnapshotItem,
  WorkspaceSourcesAudit,
} from './types'

async function jsonFetch<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init)
  if (!res.ok) {
    const txt = await res.text().catch(() => res.statusText)
    throw new Error(txt || `HTTP ${res.status}`)
  }
  return res.json() as Promise<T>
}

export const api = {
  listWorkspaces: () => jsonFetch<Workspace[]>('/api/workspaces'),
  createWorkspace: (name: string) =>
    jsonFetch<Workspace>('/api/workspaces', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, description: 'OSINT Agent Session' }),
    }),
  renameWorkspace: (id: string, name: string) =>
    jsonFetch<Workspace>(`/api/workspaces/${id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name }),
    }),
  pinWorkspace: (id: string, pinned: boolean) =>
    jsonFetch<Workspace>(`/api/workspaces/${id}/pin`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ pinned }),
    }),
  deleteWorkspace: (id: string) =>
    jsonFetch<{ deleted: boolean }>(`/api/workspaces/${id}`, { method: 'DELETE' }),

  listMessages: (workspaceId: string) =>
    jsonFetch<{ messages: ChatMessage[] }>(`/api/workspaces/${workspaceId}/messages`),

  getGraphSnapshot: (workspaceId: string) =>
    jsonFetch<GraphSnapshotData>(`/api/workspaces/${workspaceId}/graph`),
  deleteGraphNode: (nodeId: string) =>
    jsonFetch<{ deleted: boolean; id: string }>(`/api/nodes/${nodeId}`, { method: 'DELETE' }),
  deleteGraphNodeClaim: (nodeId: string, key: string, value: string) =>
    jsonFetch<unknown>(
      `/api/nodes/${nodeId}/claims?key=${encodeURIComponent(key)}&value=${encodeURIComponent(value)}`,
      { method: 'DELETE' },
    ),
  deleteGraphEdge: (edgeId: string) =>
    jsonFetch<{ deleted: boolean; id: string }>(`/api/edges/${edgeId}`, { method: 'DELETE' }),

  getDocumentSnapshot: (url: string, terms: string[], window = 10) =>
    jsonFetch<{
      found: boolean
      url: string
      doc_type?: string
      is_stale?: boolean
      wayback_url?: string
      column_headers?: string[]
      matched_line_index?: number | null
      matched_term?: string
      total_lines?: number
      window_start?: number
      window_end?: number
      lines?: Array<{ line_number: number; text: string; is_match: boolean }>
    }>(
      `/api/cache/document/snapshot?url=${encodeURIComponent(url)}&terms=${encodeURIComponent(terms.join(','))}&window=${window}`,
    ),
  getDocumentCacheStats: () =>
    jsonFetch<{
      url_entries: number
      unique_contents: number
      by_doc_type: Record<string, number>
      total_cached_chars: number
    }>('/api/cache/document/stats'),
  clearDocumentCache: (docType?: string) =>
    jsonFetch<{ deleted_urls: number; deleted_contents: number }>(
      docType ? `/api/cache/document?doc_type=${encodeURIComponent(docType)}` : '/api/cache/document',
      { method: 'DELETE' },
    ),

  listDossier: (workspaceId: string) =>
    jsonFetch<{ items: DossierItem[] }>(`/api/workspaces/${workspaceId}/dossier`),
  addDossier: (
    workspaceId: string,
    payload: {
      field_key: string
      field_value: string
      source_url?: string
      category?: string
      subject_name?: string
      subject_relation?: string
    },
  ) =>
    jsonFetch<DossierItem>(`/api/workspaces/${workspaceId}/dossier`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  updateDossier: (
    itemId: string,
    patch:
      | string
      | {
          field_key?: string
          field_value?: string
          subject_name?: string
          subject_relation?: string
        },
  ) =>
    jsonFetch<DossierItem>(`/api/dossier/${itemId}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(typeof patch === 'string' ? { field_value: patch } : patch),
    }),
  deleteDossier: (itemId: string) =>
    jsonFetch<{ deleted: boolean }>(`/api/dossier/${itemId}`, { method: 'DELETE' }),

  listSourceFeedback: (workspaceId: string) =>
    jsonFetch<{
      items: Array<{
        id: string
        workspace_id: string
        source_url: string
        normalized_url: string
        title: string
        verdict: 'REJECTED' | 'CONFIRMED'
      }>
    }>(`/api/workspaces/${workspaceId}/source-feedback`),
  addSourceFeedback: (
    workspaceId: string,
    payload: { source_url: string; verdict: 'REJECTED' | 'CONFIRMED'; title?: string },
  ) =>
    jsonFetch<{ id: string; source_url: string; verdict: 'REJECTED' | 'CONFIRMED' }>(
      `/api/workspaces/${workspaceId}/source-feedback`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),
  removeSourceFeedback: (workspaceId: string, sourceUrl: string) =>
    jsonFetch<{ deleted: boolean }>(
      `/api/workspaces/${workspaceId}/source-feedback?source_url=${encodeURIComponent(sourceUrl)}`,
      { method: 'DELETE' },
    ),

  listKeys: () => jsonFetch<{ keys: APIKeyItem[] }>('/api/integrations/keys'),
  addKey: (payload: { name: string; provider: string; api_key: string; model?: string }) =>
    jsonFetch<APIKeyItem>('/api/integrations/keys', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  toggleKey: (id: string, enabled: boolean) =>
    jsonFetch<APIKeyItem>(`/api/integrations/keys/${id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ enabled }),
    }),
  deleteKey: (id: string) =>
    jsonFetch<{ deleted: boolean }>(`/api/integrations/keys/${id}`, { method: 'DELETE' }),

  getLocalHost: () => jsonFetch<LocalHostConfig>('/api/integrations/local'),
  saveLocalHost: (cfg: LocalHostConfig) =>
    jsonFetch<LocalHostConfig>('/api/integrations/local', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(cfg),
    }),
  probeOllama: (baseUrl: string) =>
    jsonFetch<{ reachable: boolean; models: string[]; error?: string }>(
      `/api/integrations/ollama/models?base_url=${encodeURIComponent(baseUrl)}`,
    ),
  probeSearxng: (baseUrl: string) =>
    jsonFetch<{
      reachable: boolean
      json_enabled: boolean
      sample_count: number
      engines: string[]
      error: string
    }>(`/api/integrations/searxng/test?base_url=${encodeURIComponent(baseUrl)}`),

  listPlugins: () => jsonFetch<{ plugins: PluginInfo[] }>('/api/plugins'),
  togglePlugin: (pluginId: string, enabled: boolean) =>
    jsonFetch<{ plugin_id: string; enabled: boolean }>(`/api/plugins/${encodeURIComponent(pluginId)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ enabled }),
    }),
  runPlugin: (
    pluginId: string,
    payload: { query: string; event_type?: string; workspace_id?: string; target_terms?: string[] },
  ) =>
    jsonFetch<Record<string, unknown>>(`/api/plugins/${encodeURIComponent(pluginId)}/run`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  listWorkspaceEvidence: (workspaceId: string) =>
    jsonFetch<{ workspace_id: string; count: number; snapshots: EvidenceSnapshotItem[] }>(
      `/api/workspaces/${workspaceId}/evidence`,
    ),
  archiveWorkspaceEvidence: (workspaceId: string, url: string, title = '') =>
    jsonFetch<{ ok: boolean; source?: string; snapshot: EvidenceSnapshotItem }>(
      `/api/workspaces/${workspaceId}/evidence/archive`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ url, title }),
      },
    ),
  getPipelineArchitecture: () => jsonFetch<PipelineArchitectureInfo>('/api/pipeline/architecture'),
  getMcpConfig: () =>
    jsonFetch<{
      http_endpoint: string
      stdio_command: string
      antigravity_config: string
      claude_code_cli: string
      codex_cursor_config: string
    }>('/api/integrations/mcp-config'),
  testMcp: () =>
    jsonFetch<{ result?: { tools?: { name: string }[] } }>('/api/mcp', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'tools/list' }),
    }),
  getMcpActivity: (workspaceId?: string | null, limit = 30) => {
    const qs = new URLSearchParams({ limit: String(limit) })
    if (workspaceId) qs.set('workspace_id', workspaceId)
    return jsonFetch<{
      events: McpActivityEvent[]
      mcp_http_url: string
      server_time: string
    }>(`/api/mcp/activity?${qs.toString()}`)
  },
  listWorkspaceExports: (workspaceId: string) =>
    jsonFetch<{ exports: SavedExportFile[] }>(`/api/workspaces/${workspaceId}/exports`),
  getCrossWorkspaceLinks: (workspaceId: string, limit = 25) =>
    jsonFetch<{ workspace_id: string; count: number; links: CrossWorkspaceLink[] }>(
      `/api/workspaces/${workspaceId}/cross-links?limit=${limit}`,
    ),

  getGlobalGraph: (limitNodes = 240) =>
    jsonFetch<GlobalGraphData>(`/api/graph/global?limit_nodes=${limitNodes}`),

  findShortestPath: (source: string, target: string, maxHops = 5, maxPaths = 5) =>
    jsonFetch<HiddenPathResult>(
      `/api/graph/shortest-path?source=${encodeURIComponent(source)}&target=${encodeURIComponent(target)}&max_hops=${maxHops}&max_paths=${maxPaths}`,
    ),

  mergeNodes: (workspaceId: string, primaryNodeId: string, mergeNodeIds: string[]) =>
    jsonFetch<{ ok: boolean; primary_node_id: string; merged_count: number }>(
      `/api/workspaces/${workspaceId}/nodes/merge`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ primary_node_id: primaryNodeId, merge_node_ids: mergeNodeIds }),
      },
    ),

  searchEvidenceVault: (query: string, limit = 12, exactWord = false) =>
    jsonFetch<{ query: string; count: number; hits: EvidenceSearchHit[] }>(
      `/api/evidence/search?q=${encodeURIComponent(query)}&limit=${limit}&exact_word=${exactWord ? 'true' : 'false'}`,
    ),

  listHypotheses: (workspaceId: string) =>
    jsonFetch<{ workspace_id: string; count: number; hypotheses: HypothesisItem[] }>(
      `/api/workspaces/${workspaceId}/hypotheses`,
    ),

  upsertHypothesis: (
    workspaceId: string,
    payload: {
      hypothesis_id?: string
      statement: string
      status?: string
      supporting?: string[]
      contradicting?: string[]
      gaps?: string[]
      confidence?: number
    },
  ) =>
    jsonFetch<{ ok: boolean; hypothesis: HypothesisItem }>(`/api/workspaces/${workspaceId}/hypotheses`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  deleteHypothesis: (hypothesisId: string) =>
    jsonFetch<{ deleted: boolean; id: string }>(`/api/hypotheses/${encodeURIComponent(hypothesisId)}`, {
      method: 'DELETE',
    }),

  auditWorkspaceSources: (workspaceId: string, checkLive = false) =>
    jsonFetch<WorkspaceSourcesAudit>(
      `/api/workspaces/${workspaceId}/sources?check_live=${checkLive ? 'true' : 'false'}`,
    ),

  pruneWorkspaceSources: (workspaceId: string, urls: string[]) =>
    jsonFetch<{ ok: boolean; workspace_id: string; removed_refs: number }>(
      `/api/workspaces/${workspaceId}/sources/prune`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ urls }),
      },
    ),

  getGraphIntelligence: (workspaceId: string, scope: 'workspace' | 'global' = 'workspace', topKLinks = 12) =>
    jsonFetch<GraphIntelligenceData>(
      `/api/workspaces/${workspaceId}/graph/intelligence?scope=${scope}&top_k_links=${topKLinks}`,
    ),

  patchGraphEdge: (
    edgeId: string,
    payload: { status?: string; confidence?: number; evidence_quote?: string; source_url?: string },
  ) =>
    jsonFetch<GraphEdgeItem>(`/api/edges/${encodeURIComponent(edgeId)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  createGraphEdge: (
    workspaceId: string,
    payload: {
      source_id: string
      target_id: string
      relation: string
      confidence?: number
      status?: string
      evidence_quote?: string
      source_url?: string
    },
  ) =>
    jsonFetch<GraphEdgeItem>(`/api/workspaces/${workspaceId}/edges`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  inspectDocument: (url: string, target_terms: string[]) =>
    jsonFetch<{
      ok: boolean
      url: string
      doc_type?: string
      total_pages?: number
      scanned_pages_detected?: boolean
      header_hint?: string
      excerpts: { page?: number; sheet?: string; row?: number; matched_terms: string[]; line: string; context: string }[]
      error?: string
    }>('/api/tools/inspect-document', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url, target_terms }),
    }),

  extractLocalFile: (filename: string, content_b64: string) =>
    jsonFetch<{
      ok: boolean
      filename: string
      doc_type: string
      extracted_text: string
      summary?: string
      error?: string
    }>('/api/tools/extract-file', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ filename, content_b64 }),
    }),

  extractImageExif: (filename: string, content_b64: string) =>
    jsonFetch<{
      has_exif: boolean
      summary_text: string
      gps_lat?: number
      gps_lng?: number
    }>('/api/tools/extract-image-exif', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ filename, content_b64 }),
    }),

  streamChat: async (
    workspaceId: string,
    body: {
      prompt: string
      live_search: boolean
      deep_mode: boolean
      model_override: string
      image_b64?: string | null
      image_mime?: string
      geo_point?: GeoPoint | null
      attached_file_text?: string | null
    },
    onStatus: (line: string) => void,
    onDone: (payload: AssistantPayload) => void,
    signal?: AbortSignal,
  ) => {
    const res = await fetch(`/api/workspaces/${workspaceId}/chat/stream`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal,
    })
    if (!res.ok || !res.body) {
      throw new Error(`HTTP ${res.status}`)
    }
    const reader = res.body.getReader()
    const decoder = new TextDecoder('utf-8')
    let buffer = ''

    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      const blocks = buffer.split('\n\n')
      buffer = blocks.pop() || ''
      for (const block of blocks) {
        const evMatch = block.match(/event:\s*(\w+)/)
        const dataMatch = block.match(/data:\s*(.+)/s)
        if (!evMatch || !dataMatch) continue
        const evType = evMatch[1]
        let payload: Record<string, unknown>
        try {
          payload = JSON.parse(dataMatch[1])
        } catch {
          continue
        }
        if (evType === 'status') onStatus(String(payload.step || ''))
        else if (evType === 'step') onStatus(`[${payload.agent}] ${payload.action}: ${payload.detail}`)
        else if (evType === 'error') throw new Error(String(payload.error || 'Investigation stream error'))
        else if (evType === 'done') onDone(payload as unknown as AssistantPayload)
      }
    }
  },
}
