import { useEffect, useMemo, useState } from 'react'
import {
  AlertTriangle,
  BookmarkCheck,
  Check,
  ChevronDown,
  ChevronRight,
  ExternalLink,
  Eye,
  FileSearch,
  FileText,
  Pencil,
  Plus,
  Search,
  Trash2,
  User,
  Users,
  X,
} from 'lucide-react'
import { api } from '../api'
import { TRANSLATIONS } from '../i18n'
import { safeExternalUrl } from '../utils'
import type { DossierItem, Lang, SourceItem } from '../types'

interface Props {
  lang: Lang
  open: boolean
  width: number
  isResizing?: boolean
  onWidthChange: (w: number) => void
  onStartResize: (e: React.MouseEvent) => void
  onClose?: () => void
  workspaceId: string | null
  dossierItems: DossierItem[]
  inspectedSource: SourceItem | null
  targetTerms: string[]
  activeTab: 'dossier' | 'inspector'
  onTabChange: (tab: 'dossier' | 'inspector') => void
  onDossierChanged: () => Promise<void>
  onSourceUpdated: (updated: SourceItem) => void
}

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

function formatHostname(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, '')
  } catch {
    return url.slice(0, 32)
  }
}

export function RightPanel({
  lang,
  open,
  width,
  isResizing,
  onWidthChange,
  onStartResize,
  onClose,
  workspaceId,
  dossierItems,
  inspectedSource,
  targetTerms,
  activeTab,
  onTabChange,
  onDossierChanged,
  onSourceUpdated,
}: Props) {
  const t = TRANSLATIONS[lang]
  const vi = lang === 'vi'

  const [filterText, setFilterText] = useState('')
  const [addOpen, setAddOpen] = useState(false)
  const [fieldKey, setFieldKey] = useState('')
  const [fieldVal, setFieldVal] = useState('')
  const [sourceUrl, setSourceUrl] = useState('')
  const [manualNotice, setManualNotice] = useState('')

  const [editingId, setEditingId] = useState<string | null>(null)
  const [editingKey, setEditingKey] = useState('')
  const [editingVal, setEditingVal] = useState('')
  const [expandedCards, setExpandedCards] = useState<Record<string, boolean>>({})

  const [addScope, setAddScope] = useState<'primary' | 'related'>('primary')
  const [subjectName, setSubjectName] = useState('')
  const [subjectRelation, setSubjectRelation] = useState('')
  const [expandedSubjects, setExpandedSubjects] = useState<Record<string, boolean>>({})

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

  const filteredItems = useMemo(() => {
    const q = filterText.trim().toLowerCase()
    if (!q) return dossierItems
    return dossierItems.filter((it) =>
      `${it.field_key} ${it.field_value} ${it.subject_name || ''} ${it.source_url || ''}`
        .toLowerCase()
        .includes(q),
    )
  }, [dossierItems, filterText])

  const primaryItems = useMemo(
    () => filteredItems.filter((it) => !(it.subject_name || '').trim()),
    [filteredItems],
  )

  const relatedGroups = useMemo(() => {
    const map = new Map<string, { name: string; relation: string; items: DossierItem[] }>()
    for (const it of filteredItems) {
      const sName = (it.subject_name || '').trim()
      if (!sName) continue
      const key = sName.toLowerCase()
      const existing = map.get(key)
      if (existing) {
        existing.items.push(it)
        if (!existing.relation && it.subject_relation) existing.relation = it.subject_relation
      } else {
        map.set(key, {
          name: sName,
          relation: (it.subject_relation || '').trim() || (vi ? 'Người liên quan' : 'Related person'),
          items: [it],
        })
      }
    }
    return Array.from(map.values())
  }, [filteredItems, vi])

  async function handleManualAdd(e: React.FormEvent) {
    e.preventDefault()
    if (!workspaceId || !fieldKey.trim() || !fieldVal.trim()) return
    const scopedName = addScope === 'related' ? subjectName.trim() : ''
    const scopedRel = addScope === 'related' ? subjectRelation.trim() : ''
    if (addScope === 'related' && !scopedName) {
      setManualNotice(vi ? 'Vui lòng nhập tên người liên quan.' : 'Please enter related person name.')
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
      setAddOpen(false)
      await onDossierChanged()
    } catch (err) {
      setManualNotice(err instanceof Error ? err.message : 'Error')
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
    } catch (err) {
      setManualNotice(err instanceof Error ? err.message : 'Error')
    }
  }

  async function handleDelete(itemId: string) {
    try {
      await api.deleteDossier(itemId)
      await onDossierChanged()
    } catch (err) {
      setManualNotice(err instanceof Error ? err.message : 'Error')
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
    } catch (err) {
      setInspectError(err instanceof Error ? err.message : t.inspectDocErrorFallback)
    } finally {
      setInspectLoading(false)
    }
  }

  function renderDossierCard(it: DossierItem, compact = false) {
    const isEditing = editingId === it.id
    const tag = detectEpistemicTag(it.field_value)
    const cleanVal = stripEpistemicTag(it.field_value)
    const ext = safeExternalUrl(it.source_url)
    const isLong = cleanVal.length > 165
    const isExpanded = Boolean(expandedCards[it.id])

    const accentBorder =
      tag === 'FACT'
        ? 'var(--color-semantic-success)'
        : tag === 'INFERENCE'
          ? 'var(--tint-warn-fg)'
          : tag === 'VERIFY'
            ? 'var(--color-semantic-error)'
            : 'var(--color-hairline)'

    return (
      <div
        key={it.id}
        className={compact ? 'border p-2.5' : 'border p-3'}
        style={{
          background: 'var(--color-surface-card)',
          borderColor: 'var(--color-hairline)',
          borderLeft: `3px solid ${accentBorder}`,
          borderRadius: 'var(--radius-md)',
        }}
      >
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0 flex-1">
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
                placeholder={vi ? 'Tên hạng mục...' : 'Field label...'}
                className="w-full border px-2 py-1 text-[11.5px] font-medium outline-none"
                style={{
                  background: 'var(--color-canvas-soft)',
                  borderColor: 'var(--color-hairline-strong)',
                  borderRadius: 'var(--radius-xs)',
                  color: 'var(--color-ink)',
                }}
              />
            ) : (
              <div className="flex flex-wrap items-center gap-1.5">
                {tag === 'FACT' && (
                  <span
                    className="whitespace-nowrap px-1.5 py-0.5 text-[9.5px] font-medium"
                    style={{ background: 'var(--tint-success-bg)', color: 'var(--tint-success-fg)', borderRadius: 'var(--radius-xs)' }}
                  >
                    {vi ? 'Xác nhận' : 'Verified'}
                  </span>
                )}
                {tag === 'INFERENCE' && (
                  <span
                    className="whitespace-nowrap px-1.5 py-0.5 text-[9.5px] font-medium"
                    style={{ background: 'var(--tint-warn-bg)', color: 'var(--tint-warn-fg)', borderRadius: 'var(--radius-xs)' }}
                  >
                    {vi ? 'Suy luận' : 'Inferred'}
                  </span>
                )}
                {tag === 'VERIFY' && (
                  <span
                    className="whitespace-nowrap px-1.5 py-0.5 text-[9.5px] font-medium"
                    style={{ background: 'var(--tint-error-bg)', color: 'var(--tint-error-fg)', borderRadius: 'var(--radius-xs)' }}
                  >
                    {vi ? 'Cần kiểm tra' : 'Check'}
                  </span>
                )}
                <span className="text-[11.5px] font-semibold" style={{ color: 'var(--color-ink)' }}>
                  {it.field_key}
                </span>
              </div>
            )}
          </div>

          <div className="flex shrink-0 items-center gap-0.5">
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
                  <Pencil className="h-3 w-3" />
                </button>
                <button
                  onClick={() => handleDelete(it.id)}
                  className="p-1"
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
            rows={3}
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
            className="mt-1.5 w-full border p-2 text-[12px] outline-none"
            style={{
              background: 'var(--color-canvas-soft)',
              borderColor: 'var(--color-hairline-strong)',
              borderRadius: 'var(--radius-sm)',
              color: 'var(--color-ink)',
            }}
          />
        ) : (
          <div className="mt-1.5">
            <div
              className={`text-[12.5px] leading-relaxed ${isLong && !isExpanded ? 'line-clamp-3' : ''}`}
              style={{ color: 'var(--color-body)' }}
            >
              {cleanVal}
            </div>
            {isLong && (
              <button
                type="button"
                onClick={() => setExpandedCards((prev) => ({ ...prev, [it.id]: !isExpanded }))}
                className="mt-0.5 text-[11px] font-medium hover:underline"
                style={{ color: 'var(--color-primary)' }}
              >
                {isExpanded ? (vi ? 'Thu gọn' : 'Show less') : vi ? 'Xem thêm' : 'Read more'}
              </button>
            )}
          </div>
        )}

        {ext && (
          <a
            href={ext}
            target="_blank"
            rel="noopener noreferrer"
            className="mt-1.5 inline-flex max-w-full items-center gap-1 whitespace-nowrap font-mono text-[10.5px] hover:underline"
            style={{ color: 'var(--color-muted)' }}
          >
            <ExternalLink className="h-2.5 w-2.5 shrink-0" />
            <span className="truncate">{formatHostname(ext)}</span>
          </a>
        )}
      </div>
    )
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
            vi
              ? 'Kéo để chỉnh độ rộng cột phải (Nháy đúp để về mặc định 368px)'
              : 'Drag to resize right drawer (Double-click to reset 368px)'
          }
        >
          <div
            className="h-full w-[2px] opacity-0 transition-opacity group-hover:opacity-100"
            style={{ background: 'var(--color-hairline-strong)' }}
          />
        </div>
      )}

      <div className="flex h-full flex-col overflow-hidden" style={{ width: `${width}px` }}>
        {/* Clean 2-Tab Header (Hồ sơ & Trích dẫn) */}
        <div
          className="app-chrome flex h-12 shrink-0 items-center justify-between gap-2 border-b px-4"
          style={{ borderColor: 'var(--color-hairline)' }}
        >
          <div className="flex items-center gap-4">
            {(
              [
                ['dossier', t.tabDossier(dossierItems.length), BookmarkCheck],
                ['inspector', t.tabInspector, Eye],
              ] as const
            ).map(([id, label, Icon]) => {
              const isActive = activeTab === id
              return (
                <button
                  key={id}
                  onClick={() => onTabChange(id)}
                  className="inline-flex h-12 shrink-0 items-center gap-1.5 whitespace-nowrap border-b-2 text-[12.5px] font-medium transition-colors"
                  style={{
                    borderColor: isActive ? 'var(--color-primary)' : 'transparent',
                    color: isActive ? 'var(--color-ink)' : 'var(--color-muted)',
                  }}
                >
                  <Icon className="h-3.5 w-3.5 shrink-0" />
                  <span>{label}</span>
                </button>
              )
            })}
          </div>
          {onClose && (
            <button
              onClick={onClose}
              className="agy-menu-item shrink-0 p-1"
              style={{ color: 'var(--color-muted)', borderRadius: 'var(--radius-xs)' }}
              title={vi ? 'Thu gọn cột phải' : 'Close drawer'}
            >
              <X className="h-4 w-4" />
            </button>
          )}
        </div>

        {/* Tab 1: Quick Dossier */}
        {activeTab === 'dossier' && (
          <>
            {/* Compact Filter + Toggle Quick-Add Toolbar */}
            <div
              className="app-chrome flex shrink-0 items-center gap-2 border-b px-3.5 py-2"
              style={{ borderColor: 'var(--color-hairline)' }}
            >
              <div
                className="flex min-w-0 flex-1 items-center gap-1.5 border px-2 py-1"
                style={{
                  background: 'var(--color-surface-card)',
                  borderColor: 'var(--color-hairline)',
                  borderRadius: 'var(--radius-sm)',
                }}
              >
                <Search className="h-3 w-3 shrink-0" style={{ color: 'var(--color-muted)' }} />
                <input
                  value={filterText}
                  onChange={(e) => setFilterText(e.target.value)}
                  placeholder={vi ? 'Lọc nhanh hồ sơ...' : 'Filter dossier...'}
                  className="w-full bg-transparent text-[11.5px] outline-none"
                  style={{ color: 'var(--color-ink)' }}
                />
                {filterText && (
                  <button onClick={() => setFilterText('')} style={{ color: 'var(--color-muted)' }}>
                    <X className="h-3 w-3" />
                  </button>
                )}
              </div>
              <button
                type="button"
                onClick={() => setAddOpen((v) => !v)}
                className="btn-secondary h-7 px-2.5 text-[11px]"
              >
                <Plus className="h-3 w-3" />
                <span>{vi ? 'Thêm nhanh' : 'Add'}</span>
              </button>
            </div>

            {/* Collapsible Quick Add Drawer Form */}
            {addOpen && (
              <form
                onSubmit={handleManualAdd}
                className="shrink-0 space-y-2 border-b p-3"
                style={{ borderColor: 'var(--color-hairline)', background: 'var(--color-canvas-soft)' }}
              >
                <div className="flex items-center gap-1 text-[11px]">
                  <button
                    type="button"
                    onClick={() => setAddScope('primary')}
                    className="inline-flex flex-1 items-center justify-center gap-1 whitespace-nowrap border px-2 py-1 font-medium"
                    style={{
                      background: addScope === 'primary' ? 'var(--color-surface-card)' : 'transparent',
                      borderColor: addScope === 'primary' ? 'var(--color-primary)' : 'var(--color-hairline)',
                      borderRadius: 'var(--radius-sm)',
                      color: addScope === 'primary' ? 'var(--color-ink)' : 'var(--color-muted)',
                    }}
                  >
                    <User className="h-3 w-3 shrink-0" />
                    <span>{vi ? 'Mục tiêu chính' : 'Primary'}</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setAddScope('related')}
                    className="inline-flex flex-1 items-center justify-center gap-1 whitespace-nowrap border px-2 py-1 font-medium"
                    style={{
                      background: addScope === 'related' ? 'var(--color-surface-card)' : 'transparent',
                      borderColor: addScope === 'related' ? 'var(--color-primary)' : 'var(--color-hairline)',
                      borderRadius: 'var(--radius-sm)',
                      color: addScope === 'related' ? 'var(--color-ink)' : 'var(--color-muted)',
                    }}
                  >
                    <Users className="h-3 w-3 shrink-0" />
                    <span>{vi ? 'Người liên quan' : 'Related'}</span>
                  </button>
                </div>

                {addScope === 'related' && (
                  <div className="grid grid-cols-2 gap-1.5">
                    <input
                      list="right-related-names"
                      value={subjectName}
                      onChange={(e) => setSubjectName(e.target.value)}
                      placeholder={vi ? 'Tên người liên quan' : 'Related name'}
                      className="h-8 border px-2 text-[11.5px] outline-none"
                      style={{
                        background: 'var(--color-surface-card)',
                        borderColor: 'var(--color-hairline)',
                        borderRadius: 'var(--radius-sm)',
                        color: 'var(--color-ink)',
                      }}
                    />
                    <datalist id="right-related-names">
                      {relatedGroups.map((g) => (
                        <option key={g.name} value={g.name} />
                      ))}
                    </datalist>
                    <input
                      value={subjectRelation}
                      onChange={(e) => setSubjectRelation(e.target.value)}
                      placeholder={vi ? 'Vai trò / Quan hệ' : 'Relation'}
                      className="h-8 border px-2 text-[11.5px] outline-none"
                      style={{
                        background: 'var(--color-surface-card)',
                        borderColor: 'var(--color-hairline)',
                        borderRadius: 'var(--radius-sm)',
                        color: 'var(--color-ink)',
                      }}
                    />
                  </div>
                )}

                <input
                  value={fieldKey}
                  onChange={(e) => setFieldKey(e.target.value)}
                  placeholder={vi ? 'Hạng mục (VD: MST, Học hàm, Chức vụ...)' : 'Field label...'}
                  className="h-8 w-full border px-2.5 text-[12px] outline-none"
                  style={{
                    background: 'var(--color-surface-card)',
                    borderColor: 'var(--color-hairline)',
                    borderRadius: 'var(--radius-sm)',
                    color: 'var(--color-ink)',
                  }}
                  required
                />
                <textarea
                  rows={2}
                  value={fieldVal}
                  onChange={(e) => setFieldVal(e.target.value)}
                  placeholder={vi ? 'Nội dung đã xác thực...' : 'Verified value...'}
                  className="w-full border p-2 text-[12px] outline-none"
                  style={{
                    background: 'var(--color-surface-card)',
                    borderColor: 'var(--color-hairline)',
                    borderRadius: 'var(--radius-sm)',
                    color: 'var(--color-ink)',
                  }}
                  required
                />
                <div className="flex items-center gap-1.5">
                  <input
                    value={sourceUrl}
                    onChange={(e) => setSourceUrl(e.target.value)}
                    placeholder={vi ? 'URL nguồn (tùy chọn)' : 'Source URL (optional)'}
                    className="h-8 min-w-0 flex-1 border px-2.5 font-mono text-[11px] outline-none"
                    style={{
                      background: 'var(--color-surface-card)',
                      borderColor: 'var(--color-hairline)',
                      borderRadius: 'var(--radius-sm)',
                      color: 'var(--color-ink)',
                    }}
                  />
                  <button type="button" onClick={() => setAddOpen(false)} className="btn-secondary h-8 px-2.5 text-[11.5px]">
                    {vi ? 'Hủy' : 'Cancel'}
                  </button>
                  <button
                    type="submit"
                    disabled={!fieldKey.trim() || !fieldVal.trim() || (addScope === 'related' && !subjectName.trim())}
                    className="btn-primary h-8 px-3 text-[11.5px] disabled:opacity-45"
                  >
                    {vi ? 'Lưu' : 'Save'}
                  </button>
                </div>
                {manualNotice && (
                  <div className="text-[11px]" style={{ color: 'var(--color-semantic-warn)' }}>
                    {manualNotice}
                  </div>
                )}
              </form>
            )}

            {/* Cards Scroll Area */}
            <div className="flex-1 space-y-3 overflow-y-auto p-3.5">
              {filteredItems.length === 0 ? (
                <p className="py-8 text-center text-[12.5px] leading-relaxed" style={{ color: 'var(--color-muted)' }}>
                  {dossierItems.length === 0
                    ? vi
                      ? 'Chưa có mục hồ sơ nào được lưu.'
                      : 'No dossier items yet.'
                    : vi
                      ? 'Không có mục nào khớp bộ lọc.'
                      : 'No matching items.'}
                </p>
              ) : (
                <>
                  {primaryItems.length > 0 && (
                    <div className="space-y-2">
                      {relatedGroups.length > 0 && (
                        <div className="flex items-center gap-1.5 text-[11px] font-semibold" style={{ color: 'var(--color-muted)' }}>
                          <User className="h-3 w-3 shrink-0" />
                          <span>{vi ? `Mục tiêu chính (${primaryItems.length})` : `Primary Target (${primaryItems.length})`}</span>
                        </div>
                      )}
                      {primaryItems.map((it) => renderDossierCard(it))}
                    </div>
                  )}

                  {relatedGroups.length > 0 && (
                    <div className="space-y-2 pt-1">
                      <div className="flex items-center gap-1.5 text-[11px] font-semibold" style={{ color: 'var(--color-muted)' }}>
                        <Users className="h-3 w-3 shrink-0" />
                        <span>{vi ? `Người liên quan (${relatedGroups.length})` : `Related Persons (${relatedGroups.length})`}</span>
                      </div>
                      {relatedGroups.map((grp) => {
                        const isOpen = Boolean(expandedSubjects[grp.name.toLowerCase()])
                        return (
                          <div
                            key={grp.name}
                            className="overflow-hidden border"
                            style={{
                              background: 'var(--color-surface-card)',
                              borderColor: 'var(--color-hairline)',
                              borderRadius: 'var(--radius-md)',
                            }}
                          >
                            <button
                              type="button"
                              onClick={() =>
                                setExpandedSubjects((prev) => ({
                                  ...prev,
                                  [grp.name.toLowerCase()]: !prev[grp.name.toLowerCase()],
                                }))
                              }
                              className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left transition-colors"
                              style={{ background: 'var(--color-canvas-soft)' }}
                            >
                              <div className="flex min-w-0 items-center gap-2">
                                {isOpen ? (
                                  <ChevronDown className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--color-muted)' }} />
                                ) : (
                                  <ChevronRight className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--color-muted)' }} />
                                )}
                                <div className="min-w-0">
                                  <div className="truncate text-[12.5px] font-medium" style={{ color: 'var(--color-ink)' }}>
                                    {grp.name}
                                  </div>
                                  <div className="truncate font-mono text-[10.5px]" style={{ color: 'var(--color-muted)' }}>
                                    {grp.relation} · {grp.items.length} {vi ? 'mục' : 'items'}
                                  </div>
                                </div>
                              </div>
                            </button>
                            {isOpen && (
                              <div className="space-y-2 border-t p-2" style={{ borderColor: 'var(--color-hairline)' }}>
                                {grp.items.map((it) => renderDossierCard(it, true))}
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
          </>
        )}

        {/* Tab 2: Evidence & Deep PDF/Snapshot Inspector */}
        {activeTab === 'inspector' && (
          <div className="flex-1 overflow-y-auto p-3.5 text-[12.5px]">
            {!inspectedSource ? (
              <p className="py-8 text-center text-[12.5px] leading-relaxed" style={{ color: 'var(--color-muted)' }}>
                {vi
                  ? 'Bấm vào một thẻ nguồn trong khung Chat hoặc Hồ sơ để soi đoạn trích gốc và snapshot cục bộ.'
                  : 'Click a source card in Chat or Dossier to inspect its verbatim excerpt and cached snapshot.'}
              </p>
            ) : (
              <div className="space-y-3">
                <div
                  className="border p-3"
                  style={{
                    background: 'var(--color-surface-card)',
                    borderColor: 'var(--color-hairline)',
                    borderRadius: 'var(--radius-md)',
                  }}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="text-[13px] font-medium leading-snug" style={{ color: 'var(--color-ink)' }}>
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
                  <div className="mt-1 break-all font-mono text-[10.5px]" style={{ color: 'var(--color-muted)' }}>
                    {inspectedSource.url}
                  </div>
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    <span
                      className="whitespace-nowrap border px-1.5 py-0.5 font-mono text-[10.5px]"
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
                        className="whitespace-nowrap border px-1.5 py-0.5 font-mono text-[10.5px]"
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
                  className="border p-3"
                  style={{
                    background: 'var(--color-surface-card)',
                    borderColor: 'var(--color-hairline)',
                    borderRadius: 'var(--radius-md)',
                  }}
                >
                  <div className="mb-1 flex items-center gap-1.5 text-[12px] font-medium" style={{ color: 'var(--color-ink)' }}>
                    <FileText className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--color-muted)' }} />
                    <span>{t.indexedExcerptTitle}</span>
                  </div>
                  <p className="text-[12px] leading-relaxed" style={{ color: 'var(--color-body)' }}>
                    {inspectedSource.snippet || t.noSnippetFallback}
                  </p>
                </div>

                {localSnapshot?.found && localSnapshot.lines && localSnapshot.lines.length > 0 && (
                  <div
                    className="border p-3"
                    style={{
                      background: 'var(--color-surface-card)',
                      borderColor: 'var(--color-hairline)',
                      borderRadius: 'var(--radius-md)',
                    }}
                  >
                    <div className="mb-2 flex items-center justify-between gap-2">
                      <span className="font-mono text-[10.5px] font-medium" style={{ color: 'var(--color-ink)' }}>
                        {vi
                          ? `Bản lưu (${localSnapshot.doc_type || 'cache'}) · Dòng ${localSnapshot.window_start}-${localSnapshot.window_end}/${localSnapshot.total_lines}`
                          : `Snapshot (${localSnapshot.doc_type || 'cache'}) · Lines ${localSnapshot.window_start}-${localSnapshot.window_end}/${localSnapshot.total_lines}`}
                      </span>
                      {localSnapshot.wayback_url && (
                        <a
                          href={localSnapshot.wayback_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="font-mono text-[10.5px] underline"
                          style={{ color: 'var(--color-muted)' }}
                        >
                          Wayback
                        </a>
                      )}
                    </div>
                    {localSnapshot.column_headers && localSnapshot.column_headers.length > 0 && (
                      <div
                        className="mb-1.5 overflow-x-auto border px-2 py-1 font-mono text-[10.5px] font-semibold"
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
                    <div className="max-h-60 space-y-0.5 overflow-y-auto font-mono text-[10.5px] leading-[1.45]">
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
                    className="btn-secondary h-8.5 w-full text-[12px] disabled:opacity-50"
                  >
                    <FileSearch className="h-3.5 w-3.5" />
                    <span>{inspectLoading ? t.inspectDocLoading : t.inspectDocBtn}</span>
                  </button>
                )}

                {inspectError && (
                  <div
                    className="border p-2.5 text-[11.5px]"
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
                    className="flex items-start gap-2 border p-2.5 text-[11.5px]"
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
                          borderRadius: 'var(--radius-md)',
                        }}
                      >
                        <div
                          className="mb-1 flex items-center justify-between font-mono text-[10.5px]"
                          style={{ color: 'var(--color-muted)' }}
                        >
                          <span>
                            {ex.page ? t.pageLabel(ex.page) : t.sheetRowLabel(ex.sheet || 'Sheet', ex.row || 1)}
                          </span>
                          <span>{t.matchedTermsLabel(ex.matched_terms.join(', '))}</span>
                        </div>
                        <pre
                          className="whitespace-pre-wrap font-mono text-[11.5px] leading-[1.45]"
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
