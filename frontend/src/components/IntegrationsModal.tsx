import { useEffect, useState } from 'react'
import { Check, Copy, Cpu, Database, KeyRound, Lock, Play, Puzzle, Server, Trash2, X } from 'lucide-react'
import { api } from '../api'
import { DupinLogo } from './DupinLogo'
import { TRANSLATIONS } from '../i18n'
import type { APIKeyItem, Lang, LocalHostConfig, PipelineArchitectureInfo, PluginInfo } from '../types'

interface Props {
  lang: Lang
  open: boolean
  onClose: () => void
  onPluginsUpdated?: (plugins: PluginInfo[]) => void
}

type TabKey = 'mcp' | 'plugins' | 'keys' | 'local' | 'system'
type McpClientKey = 'antigravity' | 'codex' | 'claude'

export function IntegrationsModal({ lang, open, onClose, onPluginsUpdated }: Props) {
  const t = TRANSLATIONS[lang]
  const vi = lang === 'vi'

  const [tab, setTab] = useState<TabKey>('mcp')
  const [mcpClient, setMcpClient] = useState<McpClientKey>('antigravity')
  const [keys, setKeys] = useState<APIKeyItem[]>([])
  const [plugins, setPlugins] = useState<PluginInfo[]>([])
  const [testPluginId, setTestPluginId] = useState('')
  const [testQuery, setTestQuery] = useState('')
  const [testRunning, setTestRunning] = useState(false)
  const [testOutput, setTestOutput] = useState('')
  const [archInfo, setArchInfo] = useState<PipelineArchitectureInfo | null>(null)
  const [localCfg, setLocalCfg] = useState<LocalHostConfig>({
    active_mode: 'auto',
    ollama_base_url: 'http://localhost:11434',
    ollama_model: 'qwen2.5:7b',
    searxng_url: '',
  })
  const [mcpCfg, setMcpCfg] = useState({
    http_endpoint: 'http://127.0.0.1:8000/api/mcp',
    antigravity_config: '',
    claude_code_cli: '',
    codex_cursor_config: '',
  })

  // New key form
  const [kName, setKName] = useState('')
  const [kProvider, setKProvider] = useState<'gemini' | 'openai' | 'serper' | 'tavily' | 'github'>('serper')
  const [kSecret, setKSecret] = useState('')
  const [kModel, setKModel] = useState('')

  // Probe & action feedback
  const [ollamaStatus, setOllamaStatus] = useState('')
  const [searxStatus, setSearxStatus] = useState<{ ok: boolean; warn?: boolean; msg: string } | null>(null)
  const [saveMsg, setSaveMsg] = useState('')
  const [mcpTestMsg, setMcpTestMsg] = useState('')
  const [mcpTestOk, setMcpTestOk] = useState<boolean | null>(null)
  const [copiedId, setCopiedId] = useState('')
  const [cacheStats, setCacheStats] = useState<{
    url_entries: number
    unique_contents: number
    by_doc_type: Record<string, number>
    total_cached_chars: number
  } | null>(null)
  const [cacheMsg, setCacheMsg] = useState('')

  async function refreshAll() {
    const [kRes, lRes, pRes, mRes, aRes, cRes] = await Promise.all([
      api.listKeys(),
      api.getLocalHost(),
      api.listPlugins(),
      api.getMcpConfig(),
      api.getPipelineArchitecture().catch(() => null),
      api.getDocumentCacheStats().catch(() => null),
    ])
    setKeys(kRes.keys || [])
    setLocalCfg(lRes)
    const plist = pRes.plugins || []
    setPlugins(plist)
    if (!testPluginId && plist.length > 0) setTestPluginId(plist[0].id)
    onPluginsUpdated?.(plist)
    setMcpCfg(mRes)
    if (aRes) setArchInfo(aRes)
    if (cRes) setCacheStats(cRes)
  }

  useEffect(() => {
    if (!open) return
    refreshAll().catch(() => undefined)
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, onClose])

  if (!open) return null

  async function handleAddKey() {
    if (!kName.trim() || !kSecret.trim()) return
    try {
      await api.addKey({
        name: kName.trim(),
        provider: kProvider,
        api_key: kSecret.trim(),
        model: kModel.trim(),
      })
      setKName('')
      setKSecret('')
      setKModel('')
      const res = await api.listKeys()
      setKeys(res.keys || [])
    } catch (e) {
      setSaveMsg(e instanceof Error ? e.message : 'Error')
    }
  }

  async function handleToggleKey(id: string, enabled: boolean) {
    try {
      await api.toggleKey(id, enabled)
      const res = await api.listKeys()
      setKeys(res.keys || [])
    } catch {
      // ignore transient error
    }
  }

  async function handleDeleteKey(id: string) {
    try {
      await api.deleteKey(id)
      const res = await api.listKeys()
      setKeys(res.keys || [])
    } catch {
      // ignore transient error
    }
  }

  async function handleSaveLocal() {
    try {
      await api.saveLocalHost(localCfg)
      setSaveMsg(t.savedLocalHostMsg)
      const pRes = await api.listPlugins()
      setPlugins(pRes.plugins || [])
      onPluginsUpdated?.(pRes.plugins || [])
      setTimeout(() => setSaveMsg(''), 3000)
    } catch (e) {
      setSaveMsg(e instanceof Error ? e.message : 'Error')
    }
  }

  async function handleProbeOllama() {
    setOllamaStatus(t.ollamaScanning)
    try {
      const res = await api.probeOllama(localCfg.ollama_base_url)
      setOllamaStatus(
        res.reachable
          ? t.ollamaModelsResult(res.models.join(', ') || t.ollamaNoModels)
          : t.ollamaUnreachable(localCfg.ollama_base_url),
      )
    } catch {
      setOllamaStatus(t.ollamaUnreachable(localCfg.ollama_base_url))
    }
  }

  async function handleProbeSearxng() {
    const target = localCfg.searxng_url.trim() || 'http://localhost:8888'
    setLocalCfg((c) => ({ ...c, searxng_url: target }))
    setSearxStatus({ ok: false, msg: vi ? 'Đang kiểm tra kết nối...' : 'Checking connection...' })
    try {
      const res = await api.probeSearxng(target)
      if (res.reachable && res.json_enabled) {
        const eng = res.engines.length ? ` (${res.engines.join(', ')})` : ''
        setSearxStatus({
          ok: true,
          msg: vi ? `Kết nối ổn định: ${res.sample_count} kết quả mẫu${eng}` : `Connected: ${res.sample_count} sample hits${eng}`,
        })
      } else if (res.reachable && !res.json_enabled) {
        setSearxStatus({ ok: false, warn: true, msg: res.error })
      } else {
        setSearxStatus({
          ok: false,
          msg: vi ? `Không kết nối được tới ${target}` : `Cannot reach ${target}`,
        })
      }
    } catch {
      setSearxStatus({
        ok: false,
        msg: vi ? `Không kết nối được tới ${target}` : `Cannot reach ${target}`,
      })
    }
  }

  async function handleTestMcp() {
    try {
      const res = await api.testMcp()
      const names = (res.result?.tools || []).map((tool) => tool.name)
      setMcpTestOk(true)
      setMcpTestMsg(vi ? `Kết nối tốt: ${names.length} công cụ sẵn sàng` : `Connected: ${names.length} tools ready`)
    } catch (e) {
      setMcpTestOk(false)
      setMcpTestMsg(e instanceof Error ? e.message : 'MCP Error')
    }
  }

  function copyStr(id: string, text: string) {
    navigator.clipboard.writeText(text)
    setCopiedId(id)
    setTimeout(() => setCopiedId(''), 1500)
  }

  const navMeta: Record<TabKey, { title: string; subtitle: string }> = {
    mcp: {
      title: vi ? 'MCP & Agent' : 'MCP & Agents',
      subtitle: vi
        ? 'Kết nối Antigravity, Codex, Cursor hoặc Claude Code với Dupin qua MCP.'
        : 'Connect Antigravity, Codex, Cursor, or Claude Code to Dupin via MCP.',
    },
    plugins: {
      title: vi ? 'Plugins OSINT' : 'OSINT Plugins',
      subtitle: vi
        ? 'Bật/tắt và chạy thử trực tiếp các module thu thập dữ liệu công khai.'
        : 'Toggle and live-test public OSINT collector plugins.',
    },
    keys: {
      title: vi ? 'API Key' : 'API Keys',
      subtitle: vi
        ? 'Quản lý khóa tìm kiếm và AI dùng chung cho trích xuất PDF/OCR và tổng hợp.'
        : 'Manage search and AI keys for document OCR and report synthesis.',
    },
    local: {
      title: vi ? 'Tìm kiếm & AI nội bộ' : 'Search & Local AI',
      subtitle: vi
        ? 'Chọn chế độ chạy kết hợp hoặc hoàn toàn nội bộ trên máy của bạn.'
        : 'Configure hybrid cloud/local routing, local models, and search engines.',
    },
    system: {
      title: vi ? 'Bộ nhớ đệm & Hệ thống' : 'Cache & System',
      subtitle: vi
        ? 'Theo dõi bộ nhớ đệm tài liệu, trạng thái plugin và quy trình lọc nguồn.'
        : 'Manage cached documents, plugin readiness, and source filtering stages.',
    },
  }

  const clientSnippetMap: Record<McpClientKey, { label: string; code: string }> = {
    antigravity: {
      label: 'mcp_config.json',
      code: mcpCfg.antigravity_config,
    },
    codex: {
      label: 'HTTP MCP',
      code: mcpCfg.codex_cursor_config,
    },
    claude: {
      label: 'CLI Command',
      code: mcpCfg.claude_code_cli,
    },
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4 backdrop-blur-[2px]"
      style={{ background: 'var(--color-backdrop)' }}
      onClick={(e) => e.target === e.currentTarget && onClose()}
    >
      <div
        className="agy-dropdown-in flex h-[82vh] max-h-[680px] w-full max-w-4xl flex-col overflow-hidden border sm:flex-row"
        style={{
          background: 'var(--color-surface-card)',
          borderColor: 'var(--color-hairline-strong)',
          borderRadius: 'var(--radius-lg)',
          boxShadow: 'var(--shadow-popover)',
        }}
      >
        {/* Left Navigation Rail (Desktop Settings Sidebar) */}
        <aside
          className="app-chrome flex shrink-0 flex-col border-b sm:w-56 sm:border-r sm:border-b-0"
          style={{
            background: 'var(--color-sidebar)',
            borderColor: 'var(--color-hairline)',
          }}
        >
          <div className="flex items-center justify-between px-4 py-3.5 sm:pb-2">
            <span className="inline-flex items-center gap-2 text-[14px] font-semibold" style={{ color: 'var(--color-ink)' }}>
              <DupinLogo size={22} />
              <span>{vi ? 'Cài đặt' : 'Settings'}</span>
            </span>
            <button
              onClick={onClose}
              className="agy-menu-item p-1 sm:hidden"
              style={{ color: 'var(--color-muted)', borderRadius: 'var(--radius-xs)' }}
              aria-label={t.cancelBtn}
            >
              <X className="h-4 w-4" />
            </button>
          </div>

          <nav className="flex gap-1 overflow-x-auto px-2 pb-2.5 sm:flex-col sm:gap-4 sm:px-2.5 sm:py-2">
            <div className="flex gap-1 sm:flex-col">
              <div className="hidden px-2 pb-1 text-[11px] font-medium sm:block" style={{ color: 'var(--color-muted)' }}>
                {vi ? 'Kết nối' : 'Connections'}
              </div>
              {(
                [
                  ['mcp', vi ? 'MCP & Agent' : 'MCP & Agents', Cpu, 0],
                  ['plugins', vi ? 'Plugins' : 'Plugins', Puzzle, plugins.length],
                  ['keys', vi ? 'API Key' : 'API Keys', KeyRound, keys.length],
                ] as const
              ).map(([id, label, Icon, badge]) => {
                const active = tab === id
                return (
                  <button
                    key={id}
                    onClick={() => setTab(id)}
                    className="agy-nav-row flex h-8 shrink-0 items-center justify-between gap-2 px-2.5 text-[12.5px] font-medium"
                    style={{
                      background: active ? 'var(--color-surface-strong)' : 'transparent',
                      color: active ? 'var(--color-ink)' : 'var(--color-body)',
                      borderRadius: 'var(--radius-sm)',
                    }}
                  >
                    <span className="flex items-center gap-2">
                      <Icon className="h-3.5 w-3.5 shrink-0" style={{ color: active ? 'var(--color-ink)' : 'var(--color-muted)' }} />
                      <span className="whitespace-nowrap">{label}</span>
                    </span>
                    {badge > 0 && (
                      <span className="tabular-nums font-mono text-[10.5px]" style={{ color: 'var(--color-muted)' }}>
                        {badge}
                      </span>
                    )}
                  </button>
                )
              })}
            </div>

            <div className="flex gap-1 sm:flex-col">
              <div className="hidden px-2 pb-1 text-[11px] font-medium sm:block" style={{ color: 'var(--color-muted)' }}>
                {vi ? 'Hệ thống' : 'System'}
              </div>
              {(
                [
                  ['local', vi ? 'Tìm kiếm & AI nội bộ' : 'Search & Local AI', Server],
                  ['system', vi ? 'Bộ nhớ đệm & Hệ thống' : 'Cache & System', Database],
                ] as const
              ).map(([id, label, Icon]) => {
                const active = tab === id
                return (
                  <button
                    key={id}
                    onClick={() => setTab(id)}
                    className="agy-nav-row flex h-8 shrink-0 items-center gap-2 px-2.5 text-[12.5px] font-medium"
                    style={{
                      background: active ? 'var(--color-surface-strong)' : 'transparent',
                      color: active ? 'var(--color-ink)' : 'var(--color-body)',
                      borderRadius: 'var(--radius-sm)',
                    }}
                  >
                    <Icon className="h-3.5 w-3.5 shrink-0" style={{ color: active ? 'var(--color-ink)' : 'var(--color-muted)' }} />
                    <span className="whitespace-nowrap">{label}</span>
                  </button>
                )
              })}
            </div>
          </nav>
        </aside>

        {/* Right Content Area */}
        <div className="flex min-w-0 flex-1 flex-col">
          <div
            className="flex shrink-0 items-start justify-between gap-3 border-b px-6 py-3.5"
            style={{ borderColor: 'var(--color-hairline)' }}
          >
            <div className="min-w-0">
              <h2 className="text-[14px] font-semibold" style={{ color: 'var(--color-ink)' }}>
                {navMeta[tab].title}
              </h2>
              <p className="mt-0.5 text-[12px]" style={{ color: 'var(--color-muted)' }}>
                {navMeta[tab].subtitle}
              </p>
            </div>
            <button
              onClick={onClose}
              className="agy-menu-item hidden p-1.5 sm:inline-flex"
              style={{ color: 'var(--color-muted)', borderRadius: 'var(--radius-sm)' }}
              title={t.cancelBtn}
            >
              <X className="h-4 w-4" />
            </button>
          </div>

          <div className="min-h-0 flex-1 overflow-y-auto px-6 py-5">
            {tab === 'mcp' && (
              <div className="space-y-5 text-[12.5px]">
                {/* Endpoint Bar */}
                <div className="space-y-2 border-b pb-5" style={{ borderColor: 'var(--color-hairline)' }}>
                  <div className="text-[12px] font-medium" style={{ color: 'var(--color-ink)' }}>
                    {vi ? 'Địa chỉ HTTP MCP' : 'HTTP MCP Endpoint'}
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <code
                      className="flex-1 truncate border px-3 py-1.5 font-mono text-[12px]"
                      style={{
                        background: 'var(--color-canvas)',
                        borderColor: 'var(--color-hairline)',
                        borderRadius: 'var(--radius-sm)',
                        color: 'var(--color-ink)',
                      }}
                    >
                      {mcpCfg.http_endpoint || 'http://127.0.0.1:8000/api/mcp'}
                    </code>
                    <button
                      onClick={() => copyStr('endpoint', mcpCfg.http_endpoint || 'http://127.0.0.1:8000/api/mcp')}
                      className="btn-secondary inline-flex h-8 items-center gap-1.5 px-3 text-[12px]"
                    >
                      {copiedId === 'endpoint' ? <Check className="h-3.5 w-3.5" style={{ color: 'var(--color-semantic-success)' }} /> : <Copy className="h-3.5 w-3.5" />}
                      <span>{copiedId === 'endpoint' ? t.copiedBtn : t.copyBtn}</span>
                    </button>
                    <button
                      onClick={handleTestMcp}
                      className="btn-primary inline-flex h-8 items-center px-3 text-[12px]"
                    >
                      {t.testMcpBtn}
                    </button>
                  </div>
                  {mcpTestMsg && (
                    <div
                      className="text-[11.5px] font-medium"
                      style={{
                        color: mcpTestOk ? 'var(--color-semantic-success)' : 'var(--color-semantic-error)',
                      }}
                    >
                      {mcpTestMsg}
                    </div>
                  )}
                </div>

                {/* Client Config Switcher (1 focused snippet at a time) */}
                <div className="space-y-2.5 border-b pb-5" style={{ borderColor: 'var(--color-hairline)' }}>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-1 border p-0.5" style={{ background: 'var(--color-canvas-soft)', borderColor: 'var(--color-hairline)', borderRadius: 'var(--radius-md)' }}>
                      {(
                        [
                          ['antigravity', 'Antigravity'],
                          ['codex', 'Codex / Cursor'],
                          ['claude', 'Claude Code'],
                        ] as const
                      ).map(([cid, lbl]) => {
                        const active = mcpClient === cid
                        return (
                          <button
                            key={cid}
                            onClick={() => setMcpClient(cid)}
                            className="shrink-0 whitespace-nowrap px-2.5 py-1 text-[11.5px] font-medium transition-colors"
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
                    <button
                      onClick={() => copyStr(mcpClient, clientSnippetMap[mcpClient].code)}
                      className="btn-secondary inline-flex h-7 items-center gap-1.5 px-2.5 text-[11px]"
                    >
                      {copiedId === mcpClient ? <Check className="h-3 w-3" style={{ color: 'var(--color-semantic-success)' }} /> : <Copy className="h-3 w-3" />}
                      <span>{copiedId === mcpClient ? t.copiedBtn : t.copyBtn}</span>
                    </button>
                  </div>
                  <pre
                    className="min-h-[92px] overflow-x-auto border p-3 font-mono text-[11.5px] leading-relaxed"
                    style={{
                      background: 'var(--color-canvas)',
                      borderColor: 'var(--color-hairline)',
                      borderRadius: 'var(--radius-md)',
                      color: 'var(--color-body)',
                    }}
                  >
                    {clientSnippetMap[mcpClient].code || (vi ? 'Đang tải cấu hình MCP...' : 'Loading MCP config...')}
                  </pre>
                </div>

                {/* Browser Companion Extension */}
                <div className="space-y-1">
                  <div className="text-[12.5px] font-medium" style={{ color: 'var(--color-ink)' }}>
                    {t.extCardTitle}
                  </div>
                  <p className="text-[12px] leading-relaxed" style={{ color: 'var(--color-muted)' }}>
                    {t.extCardBody}
                  </p>
                </div>
              </div>
            )}

            {tab === 'plugins' && (
              <div className="space-y-6 text-[12.5px]">
                {/* Quick Live Plugin Runner */}
                <div
                  className="space-y-2.5 border p-3.5"
                  style={{
                    background: 'var(--color-canvas-soft)',
                    borderColor: 'var(--color-hairline)',
                    borderRadius: 'var(--radius-md)',
                  }}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium" style={{ color: 'var(--color-ink)' }}>
                      {vi ? 'Chạy thử Plugin trực tiếp' : 'Direct Plugin Test Runner'}
                    </span>
                    <span className="font-mono text-[10.5px]" style={{ color: 'var(--color-muted)' }}>
                      POST /api/plugins/{'{id}'}/run
                    </span>
                  </div>
                  <div className="flex flex-col gap-2 sm:flex-row">
                    <select
                      value={testPluginId}
                      onChange={(e) => setTestPluginId(e.target.value)}
                      className="h-8.5 border px-2.5 text-[12px] outline-none sm:w-52"
                      style={{
                        background: 'var(--color-surface-card)',
                        borderColor: 'var(--color-hairline)',
                        borderRadius: 'var(--radius-sm)',
                        color: 'var(--color-ink)',
                      }}
                    >
                      {plugins.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name}
                        </option>
                      ))}
                    </select>
                    <input
                      value={testQuery}
                      onChange={(e) => setTestQuery(e.target.value)}
                      placeholder={vi ? 'Nhập từ khóa, domain, tên học giả hoặc URL...' : 'Enter query, domain, scholar, or URL...'}
                      className="h-8.5 flex-1 border px-3 text-[12px] outline-none"
                      style={{
                        background: 'var(--color-surface-card)',
                        borderColor: 'var(--color-hairline)',
                        borderRadius: 'var(--radius-sm)',
                        color: 'var(--color-ink)',
                      }}
                    />
                    <button
                      disabled={testRunning || !testPluginId || !testQuery.trim()}
                      onClick={async () => {
                        setTestRunning(true)
                        setTestOutput('')
                        try {
                          const res = await api.runPlugin(testPluginId, { query: testQuery.trim() })
                          setTestOutput(JSON.stringify(res, null, 2).slice(0, 1400))
                        } catch (e) {
                          setTestOutput(e instanceof Error ? e.message : 'Run failed')
                        } finally {
                          setTestRunning(false)
                        }
                      }}
                      className="btn-primary inline-flex h-8.5 shrink-0 items-center gap-1.5 px-3 text-[12px] disabled:opacity-45"
                    >
                      <Play className="h-3 w-3" />
                      <span>{testRunning ? (vi ? 'Đang chạy...' : 'Running...') : vi ? 'Chạy thử' : 'Run'}</span>
                    </button>
                  </div>
                  {testOutput && (
                    <pre
                      className="max-h-40 overflow-auto border p-2.5 font-mono text-[11px] leading-relaxed"
                      style={{
                        background: 'var(--color-surface-card)',
                        borderColor: 'var(--color-hairline)',
                        borderRadius: 'var(--radius-sm)',
                        color: 'var(--color-body)',
                      }}
                    >
                      {testOutput}
                    </pre>
                  )}
                </div>

                {/* Registered OSINT Plugins */}
                <div className="space-y-2">
                  <div className="font-medium" style={{ color: 'var(--color-ink)' }}>
                    {vi ? `Plugins hệ thống (${plugins.length})` : `System Plugins (${plugins.length})`}
                  </div>
                  <div className="divide-y border" style={{ borderColor: 'var(--color-hairline)', borderRadius: 'var(--radius-md)' }}>
                    {plugins.map((p) => {
                      const isEnabled = p.enabled !== false
                      return (
                        <div key={p.id} className="flex items-start justify-between gap-3 px-3.5 py-2.5" style={{ borderColor: 'var(--color-hairline)' }}>
                          <div className="min-w-0 flex-1">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="font-medium" style={{ color: 'var(--color-ink)' }}>
                                {p.name}
                              </span>
                              <span className="font-mono text-[10px]" style={{ color: 'var(--color-muted)' }}>
                                {p.id} · v{p.version}
                              </span>
                              {(p.consumes?.length || 0) > 0 && (
                                <span
                                  className="px-1.5 py-0.5 font-mono text-[9.5px]"
                                  style={{ background: 'var(--tint-info-bg)', color: 'var(--tint-info-fg)', borderRadius: 'var(--radius-xs)' }}
                                >
                                  {p.consumes?.join(', ')} -&gt; {p.produces?.join(', ') || 'SOURCES'}
                                </span>
                              )}
                            </div>
                            <div className="mt-0.5 text-[11.5px]" style={{ color: 'var(--color-muted)' }}>
                              {p.health.detail}
                            </div>
                          </div>
                          <button
                            onClick={async () => {
                              try {
                                await api.togglePlugin(p.id, !isEnabled)
                                await refreshAll()
                              } catch {
                                // ignore
                              }
                            }}
                            className="btn-secondary shrink-0 px-2.5 py-1 text-[11px]"
                            style={{
                              background: isEnabled ? 'var(--tint-success-bg)' : 'var(--color-canvas-soft)',
                              color: isEnabled ? 'var(--tint-success-fg)' : 'var(--color-muted)',
                              borderColor: 'transparent',
                            }}
                          >
                            {isEnabled ? (vi ? 'Đang bật' : 'Enabled') : vi ? 'Đã tắt' : 'Disabled'}
                          </button>
                        </div>
                      )
                    })}
                  </div>
                </div>
              </div>
            )}

            {tab === 'keys' && (
              <div className="space-y-5 text-[12.5px]">
                <div className="flex items-center gap-2 text-[12px]" style={{ color: 'var(--color-muted)' }}>
                  <Lock className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--color-semantic-success)' }} />
                  <span>
                    {t.fernetNoticeBefore}
                    <strong style={{ color: 'var(--color-ink)' }}>{t.fernetNoticeBold}</strong>
                    {t.fernetNoticeAfter}
                  </span>
                </div>

                {/* Add Key Form */}
                <div
                  className="space-y-2.5 border p-3.5"
                  style={{
                    background: 'var(--color-canvas-soft)',
                    borderColor: 'var(--color-hairline)',
                    borderRadius: 'var(--radius-md)',
                  }}
                >
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-5">
                    <input
                      value={kName}
                      onChange={(e) => setKName(e.target.value)}
                      placeholder={t.keyNamePlaceholder}
                      className="h-8.5 border px-2.5 text-[12px] outline-none sm:col-span-3"
                      style={{
                        background: 'var(--color-surface-card)',
                        borderColor: 'var(--color-hairline)',
                        borderRadius: 'var(--radius-sm)',
                        color: 'var(--color-ink)',
                      }}
                    />
                    <select
                      value={kProvider}
                      onChange={(e) => setKProvider(e.target.value as APIKeyItem['provider'])}
                      className="h-8.5 border px-2.5 text-[12px] outline-none sm:col-span-2"
                      style={{
                        background: 'var(--color-surface-card)',
                        borderColor: 'var(--color-hairline)',
                        borderRadius: 'var(--radius-sm)',
                        color: 'var(--color-ink)',
                      }}
                    >
                      <option value="serper">Serper (Google Search)</option>
                      <option value="gemini">Gemini</option>
                      <option value="openai">OpenAI / Compatible</option>
                      <option value="github">GitHub Token</option>
                    </select>
                  </div>
                  <div className="flex flex-wrap gap-2 sm:flex-nowrap">
                    <input
                      type="password"
                      value={kSecret}
                      onChange={(e) => setKSecret(e.target.value)}
                      onKeyDown={(e) => e.key === 'Enter' && handleAddKey()}
                      placeholder={t.keySecretPlaceholder}
                      className="h-8.5 min-w-0 flex-1 border px-2.5 text-[12px] outline-none"
                      style={{
                        background: 'var(--color-surface-card)',
                        borderColor: 'var(--color-hairline)',
                        borderRadius: 'var(--radius-sm)',
                        color: 'var(--color-ink)',
                      }}
                    />
                    <input
                      value={kModel}
                      onChange={(e) => setKModel(e.target.value)}
                      placeholder={vi ? 'Model (tùy chọn)' : 'Model (optional)'}
                      className="h-8.5 w-full border px-2.5 text-[12px] outline-none sm:w-44"
                      style={{
                        background: 'var(--color-surface-card)',
                        borderColor: 'var(--color-hairline)',
                        borderRadius: 'var(--radius-sm)',
                        color: 'var(--color-ink)',
                      }}
                    />
                    <button
                      onClick={handleAddKey}
                      disabled={!kName.trim() || !kSecret.trim()}
                      className="btn-primary h-8.5 shrink-0 px-3.5 text-[12px] disabled:opacity-45"
                    >
                      {t.addKeyBtn}
                    </button>
                  </div>
                </div>

                {/* Flat Key List (divide-y) */}
                <div
                  className="divide-y border"
                  style={{
                    borderColor: 'var(--color-hairline)',
                    borderRadius: 'var(--radius-md)',
                  }}
                >
                  {keys.length === 0 ? (
                    <div className="p-6 text-center text-[12px]" style={{ color: 'var(--color-muted)' }}>
                      {t.noKeysEmpty}
                    </div>
                  ) : (
                    keys.map((k) => (
                      <div
                        key={k.id}
                        className="flex items-center justify-between gap-3 px-3.5 py-2.5"
                        style={{ borderColor: 'var(--color-hairline)' }}
                      >
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="font-medium" style={{ color: 'var(--color-ink)' }}>
                              {k.name}
                            </span>
                            <span className="font-mono text-[10.5px]" style={{ color: 'var(--color-muted)' }}>
                              {k.provider}
                            </span>
                            <span
                              className="font-mono text-[10.5px] font-medium"
                              style={{
                                color: k.status === 'ACTIVE' ? 'var(--color-semantic-success)' : 'var(--color-semantic-error)',
                              }}
                            >
                              {k.status}
                            </span>
                            {k.encrypted && (
                              <span className="inline-flex items-center gap-0.5 font-mono text-[10px]" style={{ color: 'var(--color-muted)' }}>
                                <Lock className="h-2.5 w-2.5" />
                                Fernet
                              </span>
                            )}
                          </div>
                          <div className="tabular-nums mt-0.5 font-mono text-[11px]" style={{ color: 'var(--color-muted)' }}>
                            {k.masked_key} {k.model ? `· ${k.model}` : ''} · {t.keyUsageLabel(k.usage_count, k.error_count)}
                          </div>
                        </div>
                        <div className="flex shrink-0 items-center gap-1.5">
                          <button
                            onClick={() => handleToggleKey(k.id, !k.enabled)}
                            className="btn-secondary h-7 px-2.5 text-[11px]"
                          >
                            {k.enabled ? t.disableBtn : t.enableBtn}
                          </button>
                          <button
                            onClick={() => handleDeleteKey(k.id)}
                            className="agy-menu-item p-1.5"
                            style={{ color: 'var(--color-semantic-error)', borderRadius: 'var(--radius-xs)' }}
                            title={t.deleteKeyTooltip}
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </div>
                    ))
                  )}
                </div>
              </div>
            )}

            {tab === 'local' && (
              <div className="space-y-5 text-[12.5px]">
                {/* Section 1: Routing Mode */}
                <div className="space-y-2 border-b pb-5" style={{ borderColor: 'var(--color-hairline)' }}>
                  <label className="block text-[12px] font-medium" style={{ color: 'var(--color-ink)' }}>
                    {t.orchestrationModeLabel}
                  </label>
                  <select
                    value={localCfg.active_mode}
                    onChange={(e) =>
                      setLocalCfg({ ...localCfg, active_mode: e.target.value as LocalHostConfig['active_mode'] })
                    }
                    className="h-9 w-full border px-2.5 text-[12.5px] outline-none"
                    style={{
                      background: 'var(--color-canvas)',
                      borderColor: 'var(--color-hairline)',
                      borderRadius: 'var(--radius-sm)',
                      color: 'var(--color-ink)',
                    }}
                  >
                    <option value="auto">{vi ? 'Tự động (Serper / Tìm kiếm nội bộ + Gemini)' : 'Automatic (Search + Gemini)'}</option>
                    <option value="gemini_pool">{t.modeGeminiPool}</option>
                    <option value="local_only">{vi ? 'Chạy hoàn toàn nội bộ (Ollama + Tìm kiếm cục bộ)' : 'Local only (Ollama + Local search)'}</option>
                    <option value="ollama_local">{vi ? 'Chỉ dùng Ollama (Không gọi AI đám mây)' : 'Ollama only (No cloud AI)'}</option>
                    <option value="metasearch_only">{t.modeMetasearchOnly}</option>
                  </select>
                  {(localCfg.active_mode === 'local_only' ||
                    localCfg.active_mode === 'ollama_local' ||
                    localCfg.active_mode === 'metasearch_only') && (
                    <p className="text-[11.5px] leading-relaxed" style={{ color: 'var(--color-muted)' }}>
                      {vi
                        ? 'Đã tắt hoàn toàn Gemini/OpenAI và Serper. Các truy vấn tìm kiếm vẫn gửi qua máy chủ tìm kiếm cục bộ của bạn.'
                        : 'Cloud LLM and Serper calls are disabled. Public search queries route through your local search instance.'}
                    </p>
                  )}
                </div>

                {/* Section 2: Ollama */}
                <div className="space-y-2 border-b pb-5" style={{ borderColor: 'var(--color-hairline)' }}>
                  <label className="block text-[12px] font-medium" style={{ color: 'var(--color-ink)' }}>
                    {t.ollamaHostLabel}
                  </label>
                  <div className="flex gap-2">
                    <input
                      value={localCfg.ollama_base_url}
                      onChange={(e) => setLocalCfg({ ...localCfg, ollama_base_url: e.target.value })}
                      className="h-8.5 flex-1 border px-3 font-mono text-[12px] outline-none"
                      style={{
                        background: 'var(--color-canvas)',
                        borderColor: 'var(--color-hairline)',
                        borderRadius: 'var(--radius-sm)',
                        color: 'var(--color-ink)',
                      }}
                    />
                    <button onClick={handleProbeOllama} className="btn-secondary h-8.5 px-3 text-[12px]">
                      {t.probeOllamaBtn}
                    </button>
                  </div>
                  <input
                    value={localCfg.ollama_model}
                    onChange={(e) => setLocalCfg({ ...localCfg, ollama_model: e.target.value })}
                    placeholder={t.ollamaModelPlaceholder}
                    className="h-8.5 w-full border px-3 font-mono text-[12px] outline-none"
                    style={{
                      background: 'var(--color-canvas)',
                      borderColor: 'var(--color-hairline)',
                      borderRadius: 'var(--radius-sm)',
                      color: 'var(--color-ink)',
                    }}
                  />
                  {ollamaStatus && (
                    <div className="text-[11.5px]" style={{ color: 'var(--color-muted)' }}>
                      {ollamaStatus}
                    </div>
                  )}
                </div>

                {/* Section 3: Fallback Local Search Engine */}
                <div className="space-y-2 border-b pb-5" style={{ borderColor: 'var(--color-hairline)' }}>
                  <label className="block text-[12px] font-medium" style={{ color: 'var(--color-ink)' }}>
                    {vi ? 'Máy chủ tìm kiếm dự phòng cục bộ' : 'Local fallback search URL'}
                  </label>
                  <div className="flex gap-2">
                    <input
                      value={localCfg.searxng_url}
                      onChange={(e) => setLocalCfg({ ...localCfg, searxng_url: e.target.value })}
                      placeholder="http://localhost:8888"
                      className="h-8.5 flex-1 border px-3 font-mono text-[12px] outline-none"
                      style={{
                        background: 'var(--color-canvas)',
                        borderColor: 'var(--color-hairline)',
                        borderRadius: 'var(--radius-sm)',
                        color: 'var(--color-ink)',
                      }}
                    />
                    <button onClick={handleProbeSearxng} className="btn-secondary h-8.5 px-3 text-[12px]">
                      {vi ? 'Kiểm tra' : 'Test'}
                    </button>
                  </div>
                  {searxStatus && (
                    <div
                      className="text-[11.5px]"
                      style={{
                        color: searxStatus.ok
                          ? 'var(--color-semantic-success)'
                          : searxStatus.warn
                            ? 'var(--color-timeline-done)'
                            : 'var(--color-semantic-error)',
                      }}
                    >
                      {searxStatus.msg}
                    </div>
                  )}
                </div>

                <div className="flex items-center justify-between">
                  <span className="text-[12px]" style={{ color: 'var(--color-semantic-success)' }}>
                    {saveMsg}
                  </span>
                  <button onClick={handleSaveLocal} className="btn-primary h-8.5 px-4 text-[12.5px]">
                    {t.saveLocalHostBtn}
                  </button>
                </div>
              </div>
            )}

            {tab === 'system' && (
              <div className="space-y-5 text-[12.5px]">
                {/* Document Cache */}
                <div
                  className="flex flex-wrap items-center justify-between gap-3 border-b pb-5"
                  style={{ borderColor: 'var(--color-hairline)' }}
                >
                  <div>
                    <div className="font-medium" style={{ color: 'var(--color-ink)' }}>
                      {vi ? 'Bộ nhớ đệm tài liệu & OCR' : 'Document & OCR cache'}
                    </div>
                    <div className="tabular-nums mt-0.5 font-mono text-[11.5px]" style={{ color: 'var(--color-muted)' }}>
                      {cacheStats
                        ? `${cacheStats.url_entries} URL · ${cacheStats.unique_contents} nội dung (${Math.round(
                            cacheStats.total_cached_chars / 1024,
                          )} KB)`
                        : '0 URL · 0 nội dung'}
                    </div>
                    {cacheMsg && (
                      <div className="mt-1 text-[11.5px]" style={{ color: 'var(--color-semantic-success)' }}>
                        {cacheMsg}
                      </div>
                    )}
                  </div>
                  <button
                    onClick={async () => {
                      try {
                        const res = await api.clearDocumentCache()
                        setCacheMsg(
                          vi
                            ? `Đã xóa ${res.deleted_urls} URL / ${res.deleted_contents} mục`
                            : `Cleared ${res.deleted_urls} URLs / ${res.deleted_contents} items`,
                        )
                        const fresh = await api.getDocumentCacheStats().catch(() => null)
                        if (fresh) setCacheStats(fresh)
                        setTimeout(() => setCacheMsg(''), 3000)
                      } catch {
                        // ignore
                      }
                    }}
                    className="btn-secondary h-8 px-3 text-[12px]"
                  >
                    {vi ? 'Xóa bộ nhớ đệm' : 'Clear cache'}
                  </button>
                </div>

                {/* Plugins list */}
                <div className="space-y-2 border-b pb-5" style={{ borderColor: 'var(--color-hairline)' }}>
                  <div className="font-medium" style={{ color: 'var(--color-ink)' }}>
                    {vi ? `Plugins đang cài (${plugins.length})` : `Installed plugins (${plugins.length})`}
                  </div>
                  <div className="divide-y border" style={{ borderColor: 'var(--color-hairline)', borderRadius: 'var(--radius-md)' }}>
                    {plugins.map((p) => (
                      <div key={p.id} className="px-3.5 py-2.5" style={{ borderColor: 'var(--color-hairline)' }}>
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-medium" style={{ color: 'var(--color-ink)' }}>
                            {p.name}{' '}
                            <span className="font-mono text-[10.5px] font-normal" style={{ color: 'var(--color-muted)' }}>
                              v{p.version}
                            </span>
                          </span>
                          <span
                            className="font-mono text-[10.5px] font-medium"
                            style={{
                              color: p.health.ready ? 'var(--color-semantic-success)' : 'var(--color-semantic-error)',
                            }}
                          >
                            {p.health.ready ? 'READY' : 'OFFLINE'}
                          </span>
                        </div>
                        <div className="mt-0.5 text-[11.5px]" style={{ color: 'var(--color-muted)' }}>
                          {p.health.detail}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>

                {/* Collapsible Pipeline Overview */}
                {archInfo && (
                  <details className="group">
                    <summary className="cursor-pointer text-[12px] font-medium" style={{ color: 'var(--color-body)' }}>
                      {vi ? 'Chi tiết quy trình lọc nguồn & manifest' : 'Filtering pipeline & manifest details'} (
                      {archInfo.username_engine.manifest.total_sites} {vi ? 'trang' : 'sites'})
                    </summary>
                    <div className="mt-2.5 divide-y border" style={{ borderColor: 'var(--color-hairline)', borderRadius: 'var(--radius-md)' }}>
                      {archInfo.layers.map((ly) => (
                        <div key={ly.layer} className="px-3.5 py-2" style={{ borderColor: 'var(--color-hairline)' }}>
                          <div className="flex items-center justify-between gap-2 text-[12px]">
                            <span className="font-medium" style={{ color: 'var(--color-ink)' }}>
                              L{ly.layer}. {ly.name}
                            </span>
                            <code className="font-mono text-[10.5px]" style={{ color: 'var(--color-muted)' }}>
                              {ly.module}
                            </code>
                          </div>
                        </div>
                      ))}
                    </div>
                  </details>
                )}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
