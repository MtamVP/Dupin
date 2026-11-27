import { useEffect, useState } from 'react'
import {
  AlertTriangle,
  BookmarkCheck,
  Check,
  ChevronDown,
  ChevronRight,
  Clock,
  Download,
  ExternalLink,
  Eye,
  FileSearch,
  FileText,
  Pencil,
  Plus,
  Trash2,
  User,
  Users,
  X,
} from 'lucide-react'
import { api } from '../api'
import { TRANSLATIONS } from '../i18n'
import { safeExternalUrl } from '../utils'
import type { DossierItem, Lang, SourceItem, TimelineEvent } from '../types'

interface Props {
  lang: Lang
  open: boolean
  width: number
  isResizing?: boolean
  onWidthChange: (w: number) => void
  onStartResize: (e: React.MouseEvent) => void
  workspaceId: string | null
  dossierItems: DossierItem[]
  timelineEvents: TimelineEvent[]
  inspectedSource: SourceItem | null
  targetTerms: string[]
  activeTab: 'dossier' | 'timeline' | 'inspector'
  onTabChange: (tab: 'dossier' | 'timeline' | 'inspector') => void
  onDossierChanged: () => Promise<void>
  onSourceUpdated: (updated: SourceItem) => void
}

export function RightPanel({
  lang,
  open,
  width,
  isResizing,
  onWidthChange,
  onStartResize,
  workspaceId,
  dossierItems,
  timelineEvents,
  inspectedSource,
  targetTerms,
  activeTab,
  onTabChange,
  onDossierChanged,
  onSourceUpdated,
}: Props) {
  const t = TRANSLATIONS[lang]

  const [fieldKey, setFieldKey] = useState('')
  const [fieldVal, setFieldVal] = useState('')
  const [sourceUrl, setSourceUrl] = useState('')
  const [manualNotice, setManualNotice] = useState('')
  const [redactExport, setRedactExport] = useState(false)
  const [exportFormat, setExportFormat] = useState<'ai-pdf' | 'ai-html' | 'ai-docx' | 'pdf' | 'docx' | 'html' | 'xlsx' | 'obsidian' | 'csv' | 'json' | 'stix'>('ai-pdf')
  const [exportLoading, setExportLoading] = useState(false)
  const [inspectLoading, setInspectLoading] = useState(false)
  const [inspectError, setInspectError] = useState('')
  const [localSnapshot, setLocalSnapshot] = useState<{
    found: boolean
    doc_type?: string
    is_stale?: boolean
    wayback_url?: string
    column_headers?: string[]
    total_lines?: number
    window_start?: number
    window_end?: number
    lines?: Array<{ line_number: number; text: string; is_match: boolean }>
  } | null>(null)

  useEffect(() => {
    let cancelled = false
    if (!inspectedSource?.url) {
      setLocalSnapshot(null)
      return
    }
    api
      .getDocumentSnapshot(inspectedSource.url, targetTerms, 10)
      .then((res) => {
        if (!cancelled) setLocalSnapshot(res)
      })
      .catch(() => {
        if (!cancelled) setLocalSnapshot(null)
      })
    return () => {
      cancelled = true
    }
  }, [inspectedSource?.url, targetTerms.join('|')])

  // Inline editing state (allows editing BOTH field_key and field_value)
  const [editingId, setEditingId] = useState<string | null>(null)
  const [editingKey, setEditingKey] = useState('')
  const [editingVal, setEditingVal] = useState('')

  // Entity-scoped Dossier state (Primary Target vs Related Persons collapsible cards)
  const [addScope, setAddScope] = useState<'primary' | 'related'>('primary')
  const [subjectName, setSubjectName] = useState('')
  const [subjectRelation, setSubjectRelation] = useState('')
  const [expandedSubjects, setExpandedSubjects] = useState<Record<string, boolean>>({})

  const primaryItems = dossierItems.filter((it) => !(it.subject_name || '').trim())
  const relatedGroups = (() => {
    const map = new Map<string, { name: string; relation: string; items: DossierItem[] }>()
    for (const it of dossierItems) {
      const sName = (it.subject_name || '').trim()
      if (!sName) continue
      const key = sName.toLowerCase()
      const existing = map.get(key)
      if (existing) {
        existing.items.push(it)
        if (!existing.relation && it.subject_relation) {
          existing.relation = it.subject_relation
        }
      } else {
        map.set(key, {
          name: sName,
          relation: (it.subject_relation || '').trim() || (lang === 'vi' ? 'Người liên quan' : 'Related person'),
          items: [it],
        })
      }
    }
    return Array.from(map.values())
  })()

  function toggleSubjectCard(name: string) {
    const k = name.toLowerCase()
    setExpandedSubjects((prev) => ({ ...prev, [k]: !prev[k] }))
  }

  async function handleManualAdd() {
    if (!workspaceId || !fieldKey.trim() || !fieldVal.trim()) return
    const scopedName = addScope === 'related' ? subjectName.trim() : ''
    const scopedRel = addScope === 'related' ? subjectRelation.trim() : ''
    if (addScope === 'related' && !scopedName) {
      setManualNotice(lang === 'vi' ? 'Vui lòng nhập tên người liên quan.' : 'Please enter the related person name.')
      return
    }
    try {
      const saved = await api.addDossier(workspaceId, {
        field_key: fieldKey.trim(),
        field_value: fieldVal.trim(),
        source_url: sourceUrl.trim(),
        subject_name: scopedName,
        subject_relation: scopedRel,
      })
      if (saved.already_exists) {
        setManualNotice(t.dossierDuplicateNotice)
        setTimeout(() => setManualNotice(''), 3000)
        return
      }
      if (scopedName) {
        setExpandedSubjects((prev) => ({ ...prev, [scopedName.toLowerCase()]: true }))
      }
      setFieldKey('')
      setFieldVal('')
      setSourceUrl('')
      setManualNotice('')
      await onDossierChanged()
    } catch (e) {
      setManualNotice(e instanceof Error ? e.message : 'Error')
    }
  }

  async function handleSaveInlineEdit(itemId: string) {
    if (!editingKey.trim() || !editingVal.trim()) return
    try {
      await api.updateDossier(itemId, {
        field_key: editingKey.trim(),
        field_value: editingVal.trim(),
      })
      setEditingId(null)
      setEditingKey('')
      setEditingVal('')
      await onDossierChanged()
    } catch (e) {
      setManualNotice(e instanceof Error ? e.message : 'Error')
    }
  }

  async function handleDelete(itemId: string) {
    try {
      await api.deleteDossier(itemId)
      await onDossierChanged()
    } catch (e) {
      setManualNotice(e instanceof Error ? e.message : 'Error')
    }
  }

  async function handleDeepInspectPdf() {
    if (!inspectedSource) return
    setInspectLoading(true)
    setInspectError('')
    try {
      const res = await api.inspectDocument(inspectedSource.url, targetTerms)
      if (!res.ok) {
        setInspectError(res.error || t.inspectDocErrorFallback)
      } else {
        onSourceUpdated({
          ...inspectedSource,
          deep_inspected: true,
          doc_type: res.doc_type,
          scanned_pdf: res.scanned_pages_detected,
          pdf_excerpts: res.excerpts,
        })
        api
          .getDocumentSnapshot(inspectedSource.url, targetTerms, 10)
          .then((snap) => setLocalSnapshot(snap))
          .catch(() => undefined)
      }
    } catch (e) {
      setInspectError(e instanceof Error ? e.message : t.inspectDocErrorFallback)
    } finally {
      setInspectLoading(false)
    }
  }

  async function triggerExport(kind: 'ai-pdf' | 'ai-html' | 'ai-docx' | 'pdf' | 'docx' | 'html' | 'xlsx' | 'obsidian' | 'csv' | 'json' | 'stix' = exportFormat) {
    if (!workspaceId) return
    const params = new URLSearchParams({
      verified_only: 'true',
      deep_read: 'true',
    })
    if (redactExport) params.set('redact', 'true')
    let endpointKind: string = kind
    if (kind === 'ai-html') {
      endpointKind = 'html'
      params.set('use_ai', 'true')
    } else if (kind === 'ai-docx') {
      endpointKind = 'docx'
      params.set('use_ai', 'true')
    }
    const url = `/api/workspaces/${workspaceId}/export/${endpointKind}?${params.toString()}`
    if (kind === 'ai-pdf' || kind === 'ai-docx') {
      setExportLoading(true)
      try {
        const resp = await fetch(url)
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
        const cdisp = resp.headers.get('Content-Disposition') || ''
        const mFile = cdisp.match(/filename="([^"]+)"/)
        const fallbackExt = kind === 'ai-docx' ? 'docx' : 'pdf'
        const filename = mFile?.[1] || `Ho_So_Chuyen_An_${workspaceId.slice(0, 8)}.${fallbackExt}`
        const blob = await resp.blob()
        const dlUrl = URL.createObjectURL(blob)
        const a = document.createElement('a')
        a.href = dlUrl
        a.download = filename
        document.body.appendChild(a)
        a.click()
        a.remove()
        URL.revokeObjectURL(dlUrl)
      } catch {
        window.open(url, '_blank')
      } finally {
        setExportLoading(false)
      }
      return
    }
    window.open(url, '_blank')
  }

  return (
    <aside
      className={`${isResizing ? '' : 'agy-sidebar-drawer'} relative flex h-full shrink-0 flex-col border-l`}
      style={{
        width: open ? `${width}px` : '0px',
        opacity: open ? 1 : 0,
        borderLeftWidth: open ? '1px' : '0px',
        background: 'var(--color-sidebar)',
        borderColor: 'var(--color-hairline)',
      }}
    >
      {open && (
        <div
          onMouseDown={onStartResize}
          onDoubleClick={() => onWidthChange(368)}
          className="group absolute top-0 left-0 z-30 h-full w-1.5 cursor-col-resize"
          title={
            lang === 'vi'
              ? 'Kéo để chỉnh độ rộng cột phải (Nháy đúp để về mặc định 368px)'
              : 'Drag to resize right sidebar (Double-click to reset 368px)'
          }
        >
          <div
            className="h-full w-[2px] opacity-0 transition-opacity group-hover:opacity-100"
            style={{ background: 'var(--color-hairline-strong)' }}
          />
        </div>
      )}
      <div className="flex h-full flex-col" style={{ width: `${width}px` }}>
        {/* Underline Tabs (DESIGN.md: underline tabs, ink active, muted inactive, NO orange/pill) */}
        <div
          className="app-chrome flex items-center gap-4 border-b px-4"
          style={{ borderColor: 'var(--color-hairline)' }}
        >
          {(
            [
              ['dossier', t.tabDossier(dossierItems.length), BookmarkCheck],
              ['timeline', t.tabTimeline(timelineEvents.length), Clock],
              ['inspector', t.tabInspector, Eye],
            ] as const
          ).map(([id, label, Icon]) => {
            const isActive = activeTab === id
            return (
              <button
                key={id}
                onClick={() => onTabChange(id)}
                className="flex h-12 items-center gap-1.5 border-b-2 text-[13px] font-medium transition-colors"
                style={{
                  borderColor: isActive ? 'var(--color-ink)' : 'transparent',
                  color: isActive ? 'var(--color-ink)' : 'var(--color-muted)',
                }}
              >
                <Icon className="h-3.5 w-3.5 shrink-0" />
                <span className="truncate">{label}</span>
              </button>
            )
          })}
        </div>

      {/* Tab 1: Verified Dossier */}
      {activeTab === 'dossier' && (
        <>
          <div
            className="app-chrome flex flex-col gap-1.5 border-b px-4 py-2.5 text-[12px]"
            style={{ borderColor: 'var(--color-hairline)' }}
          >
            <div className="flex w-full items-center gap-2">
              <select
                value={exportFormat}
                onChange={(e) => setExportFormat(e.target.value as typeof exportFormat)}
                className="h-7 min-w-0 flex-1 border px-2 text-[12px] outline-none"
                style={{
                  background: 'var(--color-surface-card)',
                  borderColor: 'var(--color-hairline)',
                  borderRadius: 'var(--radius-sm)',
                  color: 'var(--color-ink)',
                }}
              >
                <option value="ai-pdf" style={{ background: 'var(--color-surface-card)' }}>
                  {lang === 'vi' ? 'PDF Chuyên án · AI Tổng hợp (.pdf)' : 'Case-File PDF · AI Brief (.pdf)'}
                </option>
                <option value="ai-html" style={{ background: 'var(--color-surface-card)' }}>
                  {lang === 'vi' ? 'HTML In A4 Chuyên án · AI (.html)' : 'Case-File A4 HTML · AI (.html)'}
                </option>
                <option value="ai-docx" style={{ background: 'var(--color-surface-card)' }}>
                  {lang === 'vi' ? 'Word Chuyên án · AI (.docx)' : 'Case-File Word · AI (.docx)'}
                </option>
                <option value="pdf" style={{ background: 'var(--color-surface-card)' }}>
                  {lang === 'vi' ? 'PDF Chuyên án · Cục bộ (.pdf)' : 'Case-File PDF · Local (.pdf)'}
                </option>
                <option value="docx" style={{ background: 'var(--color-surface-card)' }}>
                  {lang === 'vi' ? 'Word Chuyên án · Cục bộ (.docx)' : 'Case-File Word · Local (.docx)'}
                </option>
                <option value="html" style={{ background: 'var(--color-surface-card)' }}>
                  {lang === 'vi' ? 'HTML In A4 Chuyên án · Cục bộ (.html)' : 'Case-File A4 HTML · Local (.html)'}
                </option>
                <option value="xlsx" style={{ background: 'var(--color-surface-card)' }}>
                  {lang === 'vi' ? 'Excel · 4 Sheet Tổng hợp (.xlsx)' : 'Excel · 4-Sheet Dossier (.xlsx)'}
                </option>
                <option value="obsidian" style={{ background: 'var(--color-surface-card)' }}>
                  {lang === 'vi' ? 'Obsidian / Markdown (.md)' : 'Obsidian / Markdown (.md)'}
                </option>
                <option value="csv" style={{ background: 'var(--color-surface-card)' }}>
                  {lang === 'vi' ? 'Bảng CSV (.csv)' : 'CSV Table (.csv)'}
                </option>
                <option value="json" style={{ background: 'var(--color-surface-card)' }}>
                  {lang === 'vi' ? 'Hồ sơ JSON (.json)' : 'Verified JSON (.json)'}
                </option>
                <option value="stix" style={{ background: 'var(--color-surface-card)' }}>
                  STIX 2.1 (.stix.json)
                </option>
              </select>
              <button
                onClick={() => triggerExport(exportFormat)}
                disabled={exportLoading}
                className="btn-secondary inline-flex h-7 shrink-0 items-center gap-1 px-2.5 text-[12px] disabled:opacity-60"
                title={lang === 'vi' ? 'Xuất chỉ các thông tin đã xác nhận' : 'Export verified dossier only'}
              >
                <Download className="h-3 w-3" />
                <span>{exportLoading ? (lang === 'vi' ? 'AI...' : 'AI...') : (lang === 'vi' ? 'Xuất' : 'Export')}</span>
              </button>
            </div>
            <label
              className="flex cursor-pointer items-center gap-1.5 text-[11px]"
              style={{ color: 'var(--color-muted)' }}
              title={
                lang === 'vi'
                  ? 'Khi bật: che SĐT, Email, Ngày sinh, MSSV (ví dụ 31****09) để chia sẻ báo cáo công khai an toàn. Khi tắt (mặc định): giữ nguyên 100% thông tin thật trong hồ sơ xuất ra.'
                  : t.redactPiiLabel
              }
            >
              <input
                type="checkbox"
                checked={redactExport}
                onChange={(e) => setRedactExport(e.target.checked)}
                style={{ accentColor: 'var(--color-ink)' }}
              />
              <span className="truncate">
                {lang === 'vi'
                  ? 'Che thông tin nhạy cảm (SĐT/Email/MSSV) khi chia sẻ'
                  : 'Mask sensitive PII (phone/email/ID) for sharing'}
              </span>
            </label>
          </div>

          <div className="flex-1 space-y-3 overflow-y-auto p-4">
            {dossierItems.length === 0 ? (
              <p className="text-[13px] leading-[1.5]" style={{ color: 'var(--color-muted)' }}>
                {t.dossierEmptyBeforeBold}
                {t.dossierEmptyBold1}
                {t.dossierEmptyMid}
                {t.dossierEmptyBold2}
                {t.dossierEmptyAfter}
              </p>
            ) : (
              <>
                {/* Section 1: Primary Target */}
                {primaryItems.length > 0 && (
                  <div className="space-y-2">
                    {relatedGroups.length > 0 && (
                      <div
                        className="flex items-center gap-1.5 text-[11px] font-semibold tracking-wide uppercase"
                        style={{ color: 'var(--color-muted)' }}
                      >
                        <User className="h-3 w-3" />
                        <span>{lang === 'vi' ? `Mục tiêu chính (${primaryItems.length})` : `Primary Target (${primaryItems.length})`}</span>
                      </div>
                    )}
                    {primaryItems.map((it) => {
                      const isEditing = editingId === it.id
                      return (
                        <div
                          key={it.id}
                          className="border p-3"
                          style={{
                            background: 'var(--color-surface-card)',
                            borderColor: 'var(--color-hairline)',
                            borderRadius: 'var(--radius-lg)',
                          }}
                        >
                          <div className="flex items-center justify-between gap-2">
                            {isEditing ? (
                              <input
                                value={editingKey}
                                onChange={(e) => setEditingKey(e.target.value)}
                                onKeyDown={(e) => {
                                  if (e.key === 'Enter') {
                                    e.preventDefault()
                                    handleSaveInlineEdit(it.id)
                                  } else if (e.key === 'Escape') {
                                    setEditingId(null)
                                  }
                                }}
                                placeholder={lang === 'vi' ? 'Tên thẻ...' : 'Field label...'}
                                className="min-w-0 flex-1 border px-2 py-1 font-mono text-[12px] outline-none"
                                style={{
                                  background: 'var(--color-canvas-soft)',
                                  borderColor: 'var(--color-hairline-strong)',
                                  borderRadius: 'var(--radius-sm)',
                                  color: 'var(--color-ink)',
                                }}
                              />
                            ) : (
                              <span className="font-mono text-[12px] font-medium" style={{ color: 'var(--color-muted)' }}>
                                {it.field_key}
                              </span>
                            )}
                            <div className="flex shrink-0 items-center gap-1">
                              {isEditing ? (
                                <>
                                  <button
                                    onClick={() => handleSaveInlineEdit(it.id)}
                                    className="p-1"
                                    style={{ color: 'var(--color-semantic-success)' }}
                                    title={t.saveBtn}
                                  >
                                    <Check className="h-3.5 w-3.5" />
                                  </button>
                                  <button
                                    onClick={() => setEditingId(null)}
                                    className="p-1"
                                    style={{ color: 'var(--color-muted)' }}
                                    title={t.cancelBtn}
                                  >
                                    <X className="h-3.5 w-3.5" />
                                  </button>
                                </>
                              ) : (
                                <>
                                  <button
                                    onClick={() => {
                                      setEditingId(it.id)
                                      setEditingKey(it.field_key)
                                      setEditingVal(it.field_value)
                                    }}
                                    className="p-1"
                                    style={{ color: 'var(--color-muted)' }}
                                    title={t.editTooltip}
                                  >
                                    <Pencil className="h-3.5 w-3.5" />
                                  </button>
                                  <button
                                    onClick={() => handleDelete(it.id)}
                                    className="p-1"
                                    style={{ color: 'var(--color-muted)' }}
                                    title={t.deleteTooltip}
                                  >
                                    <Trash2 className="h-3.5 w-3.5" />
                                  </button>
                                </>
                              )}
                            </div>
                          </div>

                          {isEditing ? (
                            <textarea
                              rows={2}
                              autoFocus
                              value={editingVal}
                              onChange={(e) => setEditingVal(e.target.value)}
                              onKeyDown={(e) => {
                                if (e.key === 'Enter' && !e.shiftKey) {
                                  e.preventDefault()
                                  handleSaveInlineEdit(it.id)
                                } else if (e.key === 'Escape') {
                                  setEditingId(null)
                                }
                              }}
                              className="mt-1.5 w-full border p-2 text-[13px] outline-none"
                              style={{
                                background: 'var(--color-canvas-soft)',
                                borderColor: 'var(--color-hairline-strong)',
                                borderRadius: 'var(--radius-sm)',
                                color: 'var(--color-ink)',
                              }}
                            />
                          ) : (
                            <div className="mt-1 text-[14px] leading-[1.5]" style={{ color: 'var(--color-ink)' }}>
                              {it.field_value}
                            </div>
                          )}

                          {safeExternalUrl(it.source_url) && (
                            <a
                              href={safeExternalUrl(it.source_url)!}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="mt-1.5 inline-flex max-w-full items-center gap-1 truncate font-mono text-[11px] hover:underline"
                              style={{ color: 'var(--color-muted)' }}
                            >
                              <ExternalLink className="h-3 w-3 shrink-0" />
                              <span className="truncate">{it.source_url}</span>
                            </a>
                          )}
                        </div>
                      )
                    })}
                  </div>
                )}

                {/* Section 2: Related Persons (Collapsible Entity-Scoped Cards) */}
                {relatedGroups.length > 0 && (
                  <div className="space-y-2 pt-1">
                    <div
                      className="flex items-center gap-1.5 text-[11px] font-semibold tracking-wide uppercase"
                      style={{ color: 'var(--color-muted)' }}
                    >
                      <Users className="h-3 w-3" />
                      <span>
                        {lang === 'vi'
                          ? `Người liên quan / Người thân (${relatedGroups.length})`
                          : `Related Persons (${relatedGroups.length})`}
                      </span>
                    </div>
                    {relatedGroups.map((grp) => {
                      const isOpen = !!expandedSubjects[grp.name.toLowerCase()]
                      return (
                        <div
                          key={grp.name}
                          className="overflow-hidden border"
                          style={{
                            background: 'var(--color-surface-card)',
                            borderColor: 'var(--color-hairline)',
                            borderRadius: 'var(--radius-lg)',
                          }}
                        >
                          <button
                            type="button"
                            onClick={() => toggleSubjectCard(grp.name)}
                            className="flex w-full items-center justify-between gap-2 px-3 py-2.5 text-left transition-colors hover:opacity-90"
                            style={{ background: 'var(--color-canvas-soft)' }}
                          >
                            <div className="flex min-w-0 items-center gap-2">
                              {isOpen ? (
                                <ChevronDown className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--color-muted)' }} />
                              ) : (
                                <ChevronRight className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--color-muted)' }} />
                              )}
                              <div className="min-w-0">
                                <div className="truncate text-[13px] font-medium" style={{ color: 'var(--color-ink)' }}>
                                  {grp.name}
                                </div>
                                <div className="truncate font-mono text-[11px]" style={{ color: 'var(--color-muted)' }}>
                                  {grp.relation} · {grp.items.length} {lang === 'vi' ? 'mục' : 'items'}
                                </div>
                              </div>
                            </div>
                          </button>

                          {isOpen && (
                            <div className="space-y-2 border-t p-2.5" style={{ borderColor: 'var(--color-hairline)' }}>
                              {grp.items.map((it) => {
                                const isEditing = editingId === it.id
                                return (
                                  <div
                                    key={it.id}
                                    className="border p-2.5"
                                    style={{
                                      background: 'var(--color-canvas-soft)',
                                      borderColor: 'var(--color-hairline)',
                                      borderRadius: 'var(--radius-md)',
                                    }}
                                  >
                                    <div className="flex items-center justify-between gap-2">
                                      {isEditing ? (
                                        <input
                                          value={editingKey}
                                          onChange={(e) => setEditingKey(e.target.value)}
                                          onKeyDown={(e) => {
                                            if (e.key === 'Enter') {
                                              e.preventDefault()
                                              handleSaveInlineEdit(it.id)
                                            } else if (e.key === 'Escape') {
                                              setEditingId(null)
                                            }
                                          }}
                                          className="min-w-0 flex-1 border px-2 py-0.5 font-mono text-[11px] outline-none"
                                          style={{
                                            background: 'var(--color-surface-card)',
                                            borderColor: 'var(--color-hairline-strong)',
                                            borderRadius: 'var(--radius-sm)',
                                            color: 'var(--color-ink)',
                                          }}
                                        />
                                      ) : (
                                        <span className="font-mono text-[11px] font-medium" style={{ color: 'var(--color-muted)' }}>
                                          {it.field_key}
                                        </span>
                                      )}
                                      <div className="flex shrink-0 items-center gap-1">
                                        {isEditing ? (
                                          <>
                                            <button
                                              onClick={() => handleSaveInlineEdit(it.id)}
                                              className="p-0.5"
                                              style={{ color: 'var(--color-semantic-success)' }}
                                              title={t.saveBtn}
                                            >
                                              <Check className="h-3.5 w-3.5" />
                                            </button>
                                            <button
                                              onClick={() => setEditingId(null)}
                                              className="p-0.5"
                                              style={{ color: 'var(--color-muted)' }}
                                              title={t.cancelBtn}
                                            >
                                              <X className="h-3.5 w-3.5" />
                                            </button>
                                          </>
                                        ) : (
                                          <>
                                            <button
                                              onClick={() => {
                                                setEditingId(it.id)
                                                setEditingKey(it.field_key)
                                                setEditingVal(it.field_value)
                                              }}
                                              className="p-0.5"
                                              style={{ color: 'var(--color-muted)' }}
                                              title={t.editTooltip}
                                            >
                                              <Pencil className="h-3 w-3" />
                                            </button>
                                            <button
                                              onClick={() => handleDelete(it.id)}
                                              className="p-0.5"
                                              style={{ color: 'var(--color-muted)' }}
                                              title={t.deleteTooltip}
                                            >
                                              <Trash2 className="h-3 w-3" />
                                            </button>
                                          </>
                                        )}
                                      </div>
                                    </div>
                                    {isEditing ? (
                                      <textarea
                                        rows={2}
                                        autoFocus
                                        value={editingVal}
                                        onChange={(e) => setEditingVal(e.target.value)}
                                        onKeyDown={(e) => {
                                          if (e.key === 'Enter' && !e.shiftKey) {
                                            e.preventDefault()
                                            handleSaveInlineEdit(it.id)
                                          } else if (e.key === 'Escape') {
                                            setEditingId(null)
                                          }
                                        }}
                                        className="mt-1 w-full border p-1.5 text-[12px] outline-none"
                                        style={{
                                          background: 'var(--color-surface-card)',
                                          borderColor: 'var(--color-hairline-strong)',
                                          borderRadius: 'var(--radius-sm)',
                                          color: 'var(--color-ink)',
                                        }}
                                      />
                                    ) : (
                                      <div className="mt-0.5 text-[13px] leading-[1.45]" style={{ color: 'var(--color-ink)' }}>
                                        {it.field_value}
                                      </div>
                                    )}
                                  </div>
                                )
                              })}
                              <button
                                type="button"
                                onClick={() => {
                                  setAddScope('related')
                                  setSubjectName(grp.name)
                                  setSubjectRelation(grp.relation)
                                }}
                                className="inline-flex items-center gap-1 text-[11px] hover:underline"
                                style={{ color: 'var(--color-muted)' }}
                              >
                                <Plus className="h-3 w-3" />
                                <span>
                                  {lang === 'vi' ? `Thêm thông tin cho ${grp.name}` : `Add info for ${grp.name}`}
                                </span>
                              </button>
                            </div>
                          )}
                        </div>
                      )
                    })}
                  </div>
                )}
              </>
            )}
          </div>

          <div
            className="space-y-2 border-t p-4"
            style={{ borderColor: 'var(--color-hairline)', background: 'var(--color-sidebar)' }}
          >
            {manualNotice && (
              <div className="text-[12px]" style={{ color: 'var(--color-semantic-error)' }}>
                {manualNotice}
              </div>
            )}
            <div className="flex items-center gap-1.5 text-[11px]">
              <button
                type="button"
                onClick={() => setAddScope('primary')}
                className="flex-1 border px-2 py-1 font-medium transition-colors"
                style={{
                  borderRadius: 'var(--radius-sm)',
                  borderColor: addScope === 'primary' ? 'var(--color-ink)' : 'var(--color-hairline)',
                  background: addScope === 'primary' ? 'var(--color-surface-card)' : 'transparent',
                  color: addScope === 'primary' ? 'var(--color-ink)' : 'var(--color-muted)',
                }}
              >
                {lang === 'vi' ? 'Mục tiêu chính' : 'Primary Target'}
              </button>
              <button
                type="button"
                onClick={() => setAddScope('related')}
                className="flex-1 border px-2 py-1 font-medium transition-colors"
                style={{
                  borderRadius: 'var(--radius-sm)',
                  borderColor: addScope === 'related' ? 'var(--color-ink)' : 'var(--color-hairline)',
                  background: addScope === 'related' ? 'var(--color-surface-card)' : 'transparent',
                  color: addScope === 'related' ? 'var(--color-ink)' : 'var(--color-muted)',
                }}
              >
                {lang === 'vi' ? 'Người liên quan' : 'Related Person'}
              </button>
            </div>
            {addScope === 'related' && (
              <div className="flex gap-2">
                <input
                  list="dupin-related-subjects"
                  value={subjectName}
                  onChange={(e) => setSubjectName(e.target.value)}
                  placeholder={lang === 'vi' ? 'Tên người thân / liên quan...' : 'Related person name...'}
                  className="h-8 flex-1 border px-2.5 text-[12px] outline-none"
                  style={{
                    background: 'var(--color-surface-card)',
                    borderColor: 'var(--color-hairline)',
                    borderRadius: 'var(--radius-md)',
                    color: 'var(--color-ink)',
                  }}
                />
                <datalist id="dupin-related-subjects">
                  {relatedGroups.map((g) => (
                    <option key={g.name} value={g.name} />
                  ))}
                </datalist>
                <input
                  value={subjectRelation}
                  onChange={(e) => setSubjectRelation(e.target.value)}
                  placeholder={lang === 'vi' ? 'Quan hệ (vd: Anh ruột)' : 'Relation'}
                  className="h-8 w-2/5 border px-2.5 text-[12px] outline-none"
                  style={{
                    background: 'var(--color-surface-card)',
                    borderColor: 'var(--color-hairline)',
                    borderRadius: 'var(--radius-md)',
                    color: 'var(--color-ink)',
                  }}
                />
              </div>
            )}
            <div className="flex gap-2">
              <input
                value={fieldKey}
                onChange={(e) => setFieldKey(e.target.value)}
                placeholder={t.dossierKeyPlaceholder}
                className="h-9 w-2/5 border px-2.5 text-[13px] outline-none"
                style={{
                  background: 'var(--color-surface-card)',
                  borderColor: 'var(--color-hairline)',
                  borderRadius: 'var(--radius-md)',
                  color: 'var(--color-ink)',
                }}
              />
              <input
                value={fieldVal}
                onChange={(e) => setFieldVal(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && handleManualAdd()}
                placeholder={t.dossierValPlaceholder}
                className="h-9 flex-1 border px-2.5 text-[13px] outline-none"
                style={{
                  background: 'var(--color-surface-card)',
                  borderColor: 'var(--color-hairline)',
                  borderRadius: 'var(--radius-md)',
                  color: 'var(--color-ink)',
                }}
              />
            </div>
            <div className="flex gap-2">
              <input
                value={sourceUrl}
                onChange={(e) => setSourceUrl(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && handleManualAdd()}
                placeholder={t.dossierUrlPlaceholder}
                className="h-9 flex-1 border px-2.5 font-mono text-[12px] outline-none"
                style={{
                  background: 'var(--color-surface-card)',
                  borderColor: 'var(--color-hairline)',
                  borderRadius: 'var(--radius-md)',
                  color: 'var(--color-ink)',
                }}
              />
              <button
                onClick={handleManualAdd}
                disabled={!fieldKey.trim() || !fieldVal.trim() || (addScope === 'related' && !subjectName.trim())}
                className="btn-secondary inline-flex h-9 items-center gap-1 px-3 text-[13px] disabled:opacity-45"
              >
                <Plus className="h-3.5 w-3.5" />
                <span>{t.addBtn}</span>
              </button>
            </div>
          </div>
        </>
      )}

      {/* Tab 2: Chronological Timeline */}
      {activeTab === 'timeline' && (
        <div className="flex-1 overflow-y-auto p-4">
          {timelineEvents.length === 0 ? (
            <p className="text-[13px] leading-[1.5]" style={{ color: 'var(--color-muted)' }}>
              {t.timelineEmpty}
            </p>
          ) : (
            <div className="relative ml-2 border-l pl-4" style={{ borderColor: 'var(--color-hairline-strong)' }}>
              {timelineEvents.map((ev, idx) => {
                const isConflict = ev.status === 'CONFLICT'
                const isVerified = ev.status === 'VERIFIED'
                return (
                  <div key={`${ev.year}-${idx}`} className="relative mb-4">
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-[13px] font-medium" style={{ color: 'var(--color-ink)' }}>
                        {ev.date_label}
                      </span>
                      <span
                        className="border px-1.5 py-0.5 font-mono text-[11px]"
                        style={{
                          background: 'var(--color-canvas-soft)',
                          borderColor: 'var(--color-hairline)',
                          borderRadius: 'var(--radius-xs)',
                          color: isConflict
                            ? 'var(--color-semantic-error)'
                            : isVerified
                              ? 'var(--color-semantic-success)'
                              : 'var(--color-muted)',
                        }}
                      >
                        {isConflict ? t.statusConflict : isVerified ? t.statusVerified : t.statusCandidate}
                      </span>
                    </div>
                    <div className="mt-1 text-[13px] leading-[1.5]" style={{ color: 'var(--color-body)' }}>
                      {ev.event}
                    </div>
                    {safeExternalUrl(ev.source_url) && (
                      <a
                        href={safeExternalUrl(ev.source_url)!}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="mt-0.5 inline-flex max-w-full items-center gap-1 truncate font-mono text-[11px] hover:underline"
                        style={{ color: 'var(--color-muted)' }}
                      >
                        <ExternalLink className="h-3 w-3 shrink-0" />
                        <span className="truncate">{ev.source_url}</span>
                      </a>
                    )}
                  </div>
                )
              })}
            </div>
          )}
        </div>
      )}

      {/* Tab 3: Evidence & Deep PDF Inspector */}
      {activeTab === 'inspector' && (
        <div className="flex-1 overflow-y-auto p-4 text-[13px]">
          {!inspectedSource ? (
            <p className="text-[13px] leading-[1.5]" style={{ color: 'var(--color-muted)' }}>
              {t.inspectorEmptyBeforeBold}
              {t.inspectorEmptyBold}
              {t.inspectorEmptyAfter}
            </p>
          ) : (
            <div className="space-y-3">
              <div
                className="border p-3.5"
                style={{
                  background: 'var(--color-surface-card)',
                  borderColor: 'var(--color-hairline)',
                  borderRadius: 'var(--radius-lg)',
                }}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="text-[14px] font-medium leading-snug" style={{ color: 'var(--color-ink)' }}>
                    {inspectedSource.title}
                  </div>
                  {safeExternalUrl(inspectedSource.url) && (
                    <a
                      href={safeExternalUrl(inspectedSource.url)!}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="shrink-0 p-1"
                      style={{ color: 'var(--color-muted)' }}
                      title={t.openOriginalTooltip}
                    >
                      <ExternalLink className="h-3.5 w-3.5" />
                    </a>
                  )}
                </div>
                <div className="mt-1 break-all font-mono text-[11px]" style={{ color: 'var(--color-muted)' }}>
                  {inspectedSource.url}
                </div>
                <div className="mt-2.5 flex flex-wrap gap-1.5">
                  <span
                    className="border px-1.5 py-0.5 font-mono text-[11px]"
                    style={{
                      background: 'var(--color-canvas-soft)',
                      borderColor: 'var(--color-hairline)',
                      borderRadius: 'var(--radius-xs)',
                      color: 'var(--color-ink)',
                    }}
                  >
                    {t.matchScoreLabel(inspectedSource.match_score)}
                  </span>
                  {(inspectedSource.matched_clues || []).map((c) => (
                    <span
                      key={c}
                      className="border px-1.5 py-0.5 font-mono text-[11px]"
                      style={{
                        background: 'var(--color-canvas-soft)',
                        borderColor: 'var(--color-hairline)',
                        borderRadius: 'var(--radius-xs)',
                        color: 'var(--color-body)',
                      }}
                    >
                      {c}
                    </span>
                  ))}
                </div>
              </div>

              <div
                className="border p-3.5"
                style={{
                  background: 'var(--color-surface-card)',
                  borderColor: 'var(--color-hairline)',
                  borderRadius: 'var(--radius-lg)',
                }}
              >
                <div className="mb-1.5 flex items-center gap-1.5 text-[13px] font-medium" style={{ color: 'var(--color-ink)' }}>
                  <FileText className="h-3.5 w-3.5" style={{ color: 'var(--color-muted)' }} />
                  <span>{t.indexedExcerptTitle}</span>
                </div>
                <p className="leading-[1.5]" style={{ color: 'var(--color-body)' }}>
                  {inspectedSource.snippet || t.noSnippetFallback}
                </p>
              </div>

              {localSnapshot?.found && localSnapshot.lines && localSnapshot.lines.length > 0 && (
                <div
                  className="border p-3"
                  style={{
                    background: 'var(--color-surface-card)',
                    borderColor: 'var(--color-hairline)',
                    borderRadius: 'var(--radius-lg)',
                  }}
                >
                  <div className="mb-2 flex items-center justify-between gap-2">
                    <span className="font-mono text-[11px] font-medium" style={{ color: 'var(--color-ink)' }}>
                      {lang === 'vi'
                        ? `Bản lưu cục bộ (${localSnapshot.doc_type || 'cache'}) · Dòng ${localSnapshot.window_start}–${localSnapshot.window_end}/${localSnapshot.total_lines}`
                        : `Local Snapshot (${localSnapshot.doc_type || 'cache'}) · Lines ${localSnapshot.window_start}–${localSnapshot.window_end}/${localSnapshot.total_lines}`}
                    </span>
                    {localSnapshot.wayback_url && (
                      <a
                        href={localSnapshot.wayback_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="font-mono text-[11px] underline"
                        style={{ color: 'var(--color-muted)' }}
                      >
                        Wayback
                      </a>
                    )}
                  </div>
                  {localSnapshot.column_headers && localSnapshot.column_headers.length > 0 && (
                    <div
                      className="mb-1.5 overflow-x-auto border px-2 py-1 font-mono text-[11px] font-semibold"
                      style={{
                        background: 'var(--color-canvas-soft)',
                        borderColor: 'var(--color-hairline)',
                        borderRadius: 'var(--radius-xs)',
                        color: 'var(--color-ink)',
                      }}
                    >
                      {localSnapshot.column_headers.join(' | ')}
                    </div>
                  )}
                  <div className="max-h-60 space-y-0.5 overflow-y-auto font-mono text-[11px] leading-[1.45]">
                    {localSnapshot.lines.map((ln) => (
                      <div
                        key={ln.line_number}
                        className="flex gap-2 px-1.5 py-0.5"
                        style={{
                          background: ln.is_match ? 'var(--color-canvas-soft)' : 'transparent',
                          color: ln.is_match ? 'var(--color-ink)' : 'var(--color-body)',
                          borderRadius: 'var(--radius-xs)',
                          fontWeight: ln.is_match ? 600 : 400,
                        }}
                      >
                        <span className="w-7 shrink-0 select-none text-right" style={{ color: 'var(--color-muted)' }}>
                          {ln.line_number}
                        </span>
                        <span className="break-words">{ln.text}</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {(inspectedSource.url.toLowerCase().split('?')[0].match(/\.(pdf|xlsx)$/) ||
                /\/(download|downloadfile|getfile|viewfile|storage\/download|attachments?|tai-file)/i.test(
                  inspectedSource.url,
                ) ||
                /(static2\.vietstock\.vn|cafef1\.mediacdn\.vn)/i.test(inspectedSource.url)) && (
                <button
                  disabled={inspectLoading}
                  onClick={handleDeepInspectPdf}
                  className="btn-secondary flex h-9 w-full items-center justify-center gap-1.5 text-[13px] disabled:opacity-50"
                >
                  <FileSearch className="h-3.5 w-3.5" />
                  <span>{inspectLoading ? t.inspectDocLoading : t.inspectDocBtn}</span>
                </button>
              )}

              {inspectError && (
                <div
                  className="border p-2.5 text-[12px]"
                  style={{
                    background: 'var(--color-surface-card)',
                    borderColor: 'var(--color-hairline)',
                    borderRadius: 'var(--radius-md)',
                    color: 'var(--color-semantic-error)',
                  }}
                >
                  {inspectError}
                </div>
              )}

              {inspectedSource.scanned_pdf && (
                <div
                  className="flex items-start gap-2 border p-2.5 text-[12px]"
                  style={{
                    background: 'var(--color-canvas-soft)',
                    borderColor: 'var(--color-hairline)',
                    borderRadius: 'var(--radius-md)',
                    color: 'var(--color-body)',
                  }}
                >
                  <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                  <span>
                    {t.scannedPdfNoticeBefore}
                    {t.scannedPdfNoticeBold}
                    {t.scannedPdfNoticeAfter}
                  </span>
                </div>
              )}

              {inspectedSource.pdf_excerpts && inspectedSource.pdf_excerpts.length > 0 && (
                <div className="space-y-2">
                  <div className="caption-uppercase">
                    {t.extractedLinesTitle(inspectedSource.pdf_excerpts.length)}
                  </div>
                  {inspectedSource.pdf_excerpts.map((ex, i) => (
                    <div
                      key={i}
                      className="border p-3"
                      style={{
                        background: 'var(--color-surface-card)',
                        borderColor: 'var(--color-hairline)',
                        borderRadius: 'var(--radius-lg)',
                      }}
                    >
                      <div
                        className="mb-1 flex items-center justify-between font-mono text-[11px]"
                        style={{ color: 'var(--color-muted)' }}
                      >
                        <span>
                          {ex.page ? t.pageLabel(ex.page) : t.sheetRowLabel(ex.sheet || 'Sheet', ex.row || 1)}
                        </span>
                        <span>{t.matchedTermsLabel(ex.matched_terms.join(', '))}</span>
                      </div>
                      <pre
                        className="whitespace-pre-wrap font-mono text-[12px] leading-[1.5]"
                        style={{ color: 'var(--color-ink)' }}
                      >
                        {ex.context}
                      </pre>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      )}
      </div>
    </aside>
  )
}
