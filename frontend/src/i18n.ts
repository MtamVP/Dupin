import type { Lang } from './types'

export interface Translations {
  appSubtitle: string
  // Sidebar
  newSession: string
  defaultSessionPrefix: string
  searchSessionsPlaceholder: string
  noMatchingSessions: string
  backgroundRunningTooltip: string
  renameTooltip: string
  deleteTooltip: string
  confirmDeleteBtn: string
  cancelBtn: string
  toggleSidebarTooltip: string
  toggleThemeTooltip: string
  localFirstBadge: string
  pluginsCount: (n: number) => string
  // Header
  entitiesEdges: (nodes: number, edges: number) => string
  switchLangTooltip: string
  integrationsBtn: string
  dossierToggleBtn: (count: number) => string
  // Empty State
  heroTitle: string
  heroLeadBeforeCode: string
  heroLeadCode: string
  heroLeadAfterCode: string
  quickPrompts: [string, string][]
  // Message cards
  clueTarget: string
  clueDob: string
  clueOrg: string
  clueRelation: string
  clueExclude: string
  reasoningTraceTitle: (steps: number) => string
  pipelineTelemetryLabel: string
  l2ShieldLabel: (rejected: number, total: number) => string
  copyReportTooltip: string
  copiedToast: string
  // Co-Steer
  coSteerTitle: string
  excludeAction: (neg: string) => string
  confirmTargetAction: string
  pinnedBadge: string
  // Sources
  discoveredSourcesTitle: (n: number) => string
  matchScoreBadge: (score: number) => string
  pdfDeepBadge: string
  pageLabel: (p: number) => string
  inspectCitationBtn: string
  saveToDossierBtn: string
  savedBadge: string
  sourcePinnedToast: string
  sourceAlreadyPinnedToast: string
  // Dorks
  suggestedDorksTitle: string
  copyDorkTooltip: string
  // Streaming & Stop
  streamStartLine: string
  stoppedByUserMsg: string
  streamErrorPrefix: string
  stopTooltip: string
  sendTooltip: string
  // Composer & Attachments
  composerPlaceholder: string
  addContextTooltip: string
  attachImage: string
  attachFile: string
  pickMapLocation: string
  insertPublicUrl: string
  insertUrlPlaceholder: string
  insertUrlAddBtn: string
  imageChipPrefix: string
  fileChipPrefix: string
  mapChipPrefix: string
  modelDefaultTag: string
  deepReactTooltip: string
  shortcutsHint: string
  // RightPanel
  tabDossier: (n: number) => string
  tabTimeline: (n: number) => string
  tabInspector: string
  redactPiiLabel: string
  exportObsidianTitle: string
  exportStixTitle: string
  exportCsvTitle: string
  dossierEmptyBeforeBold: string
  dossierEmptyBold1: string
  dossierEmptyMid: string
  dossierEmptyBold2: string
  dossierEmptyAfter: string
  dossierDuplicateNotice: string
  dossierKeyPlaceholder: string
  dossierValPlaceholder: string
  dossierUrlPlaceholder: string
  addBtn: string
  saveBtn: string
  editTooltip: string
  timelineEmpty: string
  statusConflict: string
  statusVerified: string
  statusCandidate: string
  inspectorEmptyBeforeBold: string
  inspectorEmptyBold: string
  inspectorEmptyAfter: string
  openOriginalTooltip: string
  matchScoreLabel: (s: number) => string
  indexedExcerptTitle: string
  noSnippetFallback: string
  inspectDocLoading: string
  inspectDocBtn: string
  inspectDocErrorFallback: string
  scannedPdfNoticeBefore: string
  scannedPdfNoticeBold: string
  scannedPdfNoticeAfter: string
  extractedLinesTitle: (n: number) => string
  sheetRowLabel: (sheet: string, row: number) => string
  matchedTermsLabel: (terms: string) => string
  // Integrations Modal
  hubTitle: string
  hubTabKeys: string
  hubTabLocal: string
  hubTabPlugins: (n: number) => string
  hubTabPipeline: string
  hubTabMcp: string
  fernetNoticeBefore: string
  fernetNoticeBold: string
  fernetNoticeAfter: string
  keyNamePlaceholder: string
  keySecretPlaceholder: string
  keyModelPlaceholder: string
  addKeyBtn: string
  noKeysEmpty: string
  keyUsageLabel: (used: number, err: number) => string
  disableBtn: string
  enableBtn: string
  deleteKeyTooltip: string
  orchestrationModeLabel: string
  modeAuto: string
  modeGeminiPool: string
  modeOllamaLocal: string
  modeMetasearchOnly: string
  ollamaHostLabel: string
  probeOllamaBtn: string
  ollamaScanning: string
  ollamaModelsResult: (models: string) => string
  ollamaNoModels: string
  ollamaUnreachable: (url: string) => string
  ollamaModelPlaceholder: string
  searxngLabel: string
  testSearxngBtn: string
  searxngTesting: string
  searxngOk: (count: number, engines: string) => string
  searxngFail: (url: string) => string
  searxngHintPrefix: string
  searxngHintOr: string
  saveLocalHostBtn: string
  savedLocalHostMsg: string
  pluginsHeaderBefore: string
  pluginsHeaderMid: string
  pluginsHeaderAfter: string
  pipelineHeader: string
  pipelineManifestSummary: (sites: number, jsonApis: number, openCircuits: number) => string
  pipelineValidBadge: string
  pipelineInvalidBadge: string
  mcpHeader: string
  testMcpBtn: string
  mcpTestResult: (n: number, names: string) => string
  copiedBtn: string
  copyBtn: string
  extCardTitle: string
  extCardBody: string
  // Map Picker
  mapTitle: string
  mapPlaceholder: string
  mapSearchBtn: string
  mapLockedCoords: (lat: string, lng: string) => string
  mapLocating: string
  mapFoundCoords: (lat: string, lng: string) => string
  mapShownFallback: string
  mapShownSimple: string
  mapCurrentCoords: (lat: string, lng: string) => string
  mapAttachBtn: string
  // Gatekeeper reject reasons
  rejectReasons: Record<string, string>
}

export const TRANSLATIONS: Record<Lang, Translations> = {
  vi: {
    appSubtitle: 'Hồ sơ tra cứu công khai',
    newSession: 'Cuộc điều tra mới',
    defaultSessionPrefix: 'Hồ sơ',
    searchSessionsPlaceholder: 'Tìm hồ sơ...',
    noMatchingSessions: 'Không tìm thấy hồ sơ phù hợp.',
    backgroundRunningTooltip: 'Đang tra cứu nền...',
    renameTooltip: 'Đổi tên',
    deleteTooltip: 'Xóa',
    confirmDeleteBtn: 'Xác nhận xóa',
    cancelBtn: 'Hủy',
    toggleSidebarTooltip: 'Đóng / Mở thanh bên (Ctrl+B)',
    toggleThemeTooltip: 'Đổi giao diện Sáng / Tối',
    localFirstBadge: 'Chạy nội bộ · Dữ liệu công khai',
    pluginsCount: (n) => `${n} plugins`,
    entitiesEdges: (nodes, edges) => `${nodes} thực thể · ${edges} liên kết`,
    switchLangTooltip: 'Đổi ngôn ngữ (VI / EN)',
    integrationsBtn: 'Cài đặt & MCP',
    dossierToggleBtn: (count) => `Hồ sơ (${count})`,
    heroTitle: 'Bắt đầu tra cứu',
    heroLeadBeforeCode: 'Nhập tên, đơn vị, công ty, số điện thoại, mã số hoặc dán ảnh. Thêm ',
    heroLeadCode: '-từ_khóa',
    heroLeadAfterCode: ' để loại bỏ kết quả trùng tên không liên quan.',
    quickPrompts: [
      ['Hồ sơ học giả & công bố khoa học', 'Geoffrey Hinton, University of Toronto'],
      ['Kỹ sư phần mềm & dự án mã nguồn mở', 'Guido van Rossum, Python, Microsoft'],
      [
        'Sinh viên & bảng điểm / danh sách trường',
        'Nguyễn Minh Anh, THPT Demo, 15/06/2005, UEH, IELTS 7.0, 31251029999',
      ],
      ['Lọc trùng tên kèm từ khóa loại trừ', 'Nguyễn Văn An, HCMUT, @nva_dev02, -ca sĩ'],
    ],
    clueTarget: 'Mục tiêu',
    clueDob: 'Ngày sinh',
    clueOrg: 'Tổ chức',
    clueRelation: 'Liên quan',
    clueExclude: 'Loại trừ',
    reasoningTraceTitle: (steps) => `Các bước xử lý (${steps})`,
    pipelineTelemetryLabel: 'Quy trình xử lý',
    l2ShieldLabel: (rejected, total) => `Đã lọc ${rejected}/${total} kết quả không khớp`,
    copyReportTooltip: 'Copy báo cáo Markdown',
    copiedToast: 'Đã copy vào bộ nhớ tạm',
    coSteerTitle: 'Có thể trùng tên, cần xác nhận',
    excludeAction: (neg) => `Loại "-${neg}"`,
    confirmTargetAction: 'Đúng người này',
    pinnedBadge: 'Đã ghim',
    discoveredSourcesTitle: (n) => `Nguồn công khai (${n})`,
    matchScoreBadge: (score) => `Khớp ${score}`,
    pdfDeepBadge: 'PDF chi tiết',
    pageLabel: (p) => `Trang ${p}`,
    inspectCitationBtn: 'Trích dẫn',
    saveToDossierBtn: 'Lưu hồ sơ',
    savedBadge: 'Đã lưu',
    sourcePinnedToast: 'Đã lưu nguồn vào Hồ sơ Tổng hợp',
    sourceAlreadyPinnedToast: 'Nguồn này đã có trong Hồ sơ Tổng hợp',
    suggestedDorksTitle: 'Từ khóa tìm kiếm gợi ý',
    copyDorkTooltip: 'Copy từ khóa',
    streamStartLine: 'Đang tìm kiếm và đối chiếu các nguồn công khai...',
    stoppedByUserMsg: 'Đã dừng tiến trình điều tra theo yêu cầu của bạn.',
    streamErrorPrefix: 'Lỗi kết nối stream',
    stopTooltip: 'Dừng tiến trình đang chạy',
    sendTooltip: 'Gửi truy vấn (Enter)',
    composerPlaceholder:
      'Nhập tên, trường, SĐT, MSSV, hoặc dán ảnh (Ctrl+V)...',
    addContextTooltip: 'Thêm ngữ cảnh (Ảnh, File, Bản đồ, URL)',
    attachImage: 'Đính kèm ảnh (Vision OCR)',
    attachFile: 'Đính kèm file văn bản / CSV',
    pickMapLocation: 'Chọn địa điểm Google Maps',
    insertPublicUrl: 'Chèn URL công khai',
    insertUrlPlaceholder: 'https://example.edu.vn/danh-sach.pdf',
    insertUrlAddBtn: 'Chèn',
    imageChipPrefix: 'Ảnh',
    fileChipPrefix: 'Tệp',
    mapChipPrefix: 'Tọa độ',
    modelDefaultTag: 'Mặc định',
    deepReactTooltip: 'Bật Deep ReAct (Mirror Pivot + Đọc sâu PDF/Excel)',
    shortcutsHint: 'Enter gửi · Shift+Enter xuống dòng · Ctrl+K phiên mới · Ctrl+B thanh bên',
    tabDossier: (n) => `Hồ sơ (${n})`,
    tabTimeline: (n) => `Timeline (${n})`,
    tabInspector: 'Trích dẫn',
    redactPiiLabel: 'Ẩn danh PII khi xuất',
    exportObsidianTitle: 'Xuất Obsidian Markdown (.md)',
    exportStixTitle: 'Xuất chuẩn tình báo mạng STIX 2.1 JSON',
    exportCsvTitle: 'Xuất bảng CSV Excel',
    dossierEmptyBeforeBold: 'Chưa có thông tin nào được ghim vào ',
    dossierEmptyBold1: 'Hồ sơ Tổng hợp',
    dossierEmptyMid: '. Bấm ',
    dossierEmptyBold2: 'Lưu Hồ sơ',
    dossierEmptyAfter: ' ở kết quả chat hoặc thêm thủ công bên dưới.',
    dossierDuplicateNotice: 'Thông tin hoặc nguồn này đã có trong Hồ sơ Tổng hợp.',
    dossierKeyPlaceholder: 'Tên trường (vd: MSSV)',
    dossierValPlaceholder: 'Giá trị đã xác nhận...',
    dossierUrlPlaceholder: 'URL nguồn (tùy chọn)',
    addBtn: 'Thêm',
    saveBtn: 'Lưu',
    editTooltip: 'Chỉnh sửa',
    timelineEmpty: 'Chưa có mốc thời gian nào.',
    statusConflict: 'XUNG ĐỘT TUỔI',
    statusVerified: 'XÁC THỰC',
    statusCandidate: 'ỨNG VIÊN',
    inspectorEmptyBeforeBold: 'Bấm nút ',
    inspectorEmptyBold: 'Trích dẫn',
    inspectorEmptyAfter: ' trên một nguồn bất kỳ để xem dòng trích từ PDF hoặc trang web.',
    openOriginalTooltip: 'Mở trang gốc',
    matchScoreLabel: (s) => `Điểm khớp: ${s}`,
    indexedExcerptTitle: 'Trích đoạn chỉ mục',
    noSnippetFallback: 'Không có mô tả.',
    inspectDocLoading: 'Đang tải và đọc file PDF/Excel...',
    inspectDocBtn: 'Đọc chi tiết file PDF/Excel này',
    inspectDocErrorFallback: 'Không đọc được nội dung file này.',
    scannedPdfNoticeBefore: 'File PDF này là bản ',
    scannedPdfNoticeBold: 'scan ảnh',
    scannedPdfNoticeAfter:
      ' (không có lớp chữ). Bạn có thể chụp màn hình vùng liên quan rồi dán Ctrl+V vào khung chat để đọc chữ từ ảnh.',
    extractedLinesTitle: (n) => `Dòng trích từ tài liệu (${n})`,
    sheetRowLabel: (sheet, row) => `${sheet} · Dòng ${row}`,
    matchedTermsLabel: (terms) => `Khớp: ${terms}`,
    hubTitle: 'Cài đặt & Kết nối',
    hubTabKeys: 'API Key',
    hubTabLocal: 'Máy chủ nội bộ',
    hubTabPlugins: (n) => `Plugins (${n})`,
    hubTabPipeline: 'Quy trình lọc',
    hubTabMcp: 'MCP & Tiện ích',
    fernetNoticeBefore: 'API key được ',
    fernetNoticeBold: 'mã hóa cục bộ',
    fernetNoticeAfter: ' trong SQLite và tự chuyển sang key khác khi hết hạn mức.',
    keyNamePlaceholder: 'Tên gợi nhớ (vd: Gemini #1, Serper #1)',
    keySecretPlaceholder: 'Dán API Key...',
    keyModelPlaceholder: 'Model mặc định (tùy chọn)',
    addKeyBtn: '+ Thêm',
    noKeysEmpty: 'Chưa có API Key nào.',
    keyUsageLabel: (used, err) => `Dùng: ${used} · Lỗi: ${err}`,
    disableBtn: 'Tắt',
    enableBtn: 'Bật',
    deleteKeyTooltip: 'Xóa Key',
    orchestrationModeLabel: 'Chế độ tìm kiếm & xử lý',
    modeAuto: 'Tự động (Gemini Pool + SearXNG ∥ ddgs)',
    modeGeminiPool: 'Ưu tiên Gemini API Pool',
    modeOllamaLocal: 'Chạy hoàn toàn nội bộ (Ollama + SearXNG ∥ ddgs)',
    modeMetasearchOnly: 'Chỉ tìm kiếm công khai (Không gọi AI)',
    ollamaHostLabel: 'Ollama Local Host',
    probeOllamaBtn: 'Kiểm tra Ollama',
    ollamaScanning: 'Đang kiểm tra Ollama...',
    ollamaModelsResult: (models) => `Model hiện có: ${models}`,
    ollamaNoModels: 'Chưa tải model',
    ollamaUnreachable: (url) => `Không kết nối được Ollama tại ${url}`,
    ollamaModelPlaceholder: 'Ollama model (vd: qwen2.5:7b)',
    searxngLabel: 'SearXNG Local URL (chạy cùng ddgs)',
    testSearxngBtn: 'Kiểm tra SearXNG',
    searxngTesting: 'Đang kiểm tra SearXNG...',
    searxngOk: (count, engines) => `SearXNG OK (${count} kết quả mẫu${engines}), sẵn sàng chạy cùng ddgs.`,
    searxngFail: (url) => `Không kết nối được SearXNG tại ${url}. Chạy: cd searxng && docker compose up -d`,
    searxngHintPrefix: 'Chạy nhanh: ',
    searxngHintOr: ' hoặc ',
    saveLocalHostBtn: 'Lưu cài đặt',
    savedLocalHostMsg: 'Đã lưu cấu hình máy chủ nội bộ.',
    pluginsHeaderBefore: 'Các plugin đang bật từ ',
    pluginsHeaderMid: ' và thư mục ',
    pluginsHeaderAfter: ':',
    pipelineHeader: 'Quy trình lọc và đối chiếu nguồn công khai',
    pipelineManifestSummary: (sites, jsonApis, openCircuits) =>
      `Quét tài khoản: ${sites} trang (${jsonApis} API xác thực) · Đang tạm ngưng: ${openCircuits}`,
    pipelineValidBadge: 'MANIFEST HỢP LỆ',
    pipelineInvalidBadge: 'MANIFEST LỖI',
    mcpHeader: 'Kết nối MCP với Antigravity, Claude Code, Codex hoặc Cursor',
    testMcpBtn: 'Kiểm tra MCP',
    mcpTestResult: (n, names) => `MCP OK (${n} công cụ): ${names}`,
    copiedBtn: 'Đã copy',
    copyBtn: 'Copy',
    extCardTitle: 'Tiện ích trình duyệt Chrome / Edge',
    extCardBody:
      'Mở chrome://extensions -> bật Developer mode -> Load unpacked -> chọn thư mục extension/ trong dự án. Khi mở trang công khai, bấm biểu tượng Dupin để gửi đoạn trích vào Hồ sơ.',
    mapTitle: 'Chọn địa điểm / tọa độ (Google Maps)',
    mapPlaceholder: 'Nhập tên trường, địa chỉ hoặc tọa độ (vd: Đại học UEH, 10.7830, 106.6950)...',
    mapSearchBtn: 'Tìm',
    mapLockedCoords: (lat, lng) => `Đã khóa tọa độ ${lat}, ${lng}`,
    mapLocating: 'Đang định vị tọa độ...',
    mapFoundCoords: (lat, lng) => `Đã lấy tọa độ: ${lat}, ${lng}`,
    mapShownFallback: 'Đã hiển thị trên Google Maps (giữ tọa độ mặc định).',
    mapShownSimple: 'Đã hiển thị trên Google Maps.',
    mapCurrentCoords: (lat, lng) => `Tọa độ hiện tại: ${lat}, ${lng}`,
    mapAttachBtn: 'Đính kèm tọa độ này',
    rejectReasons: {
      junk_url: 'URL rác',
      negative_veto: 'Loại trừ',
      temporal_seniority_veto: 'Lệch học hàm/tuổi',
      temporal_grade_age_veto: 'Lệch năm học/tuổi',
      no_target_match: 'Không khớp mục tiêu',
      low_score_pruned: 'Điểm thấp',
      user_rejected_source: 'Đã đánh dấu sai',
      unverified_rotated_out: 'Nhường chỗ tin mới',
    },
  },
  en: {
    appSubtitle: 'Public Research Workspace',
    newSession: 'New Investigation',
    defaultSessionPrefix: 'Case',
    searchSessionsPlaceholder: 'Filter cases...',
    noMatchingSessions: 'No matching cases.',
    backgroundRunningTooltip: 'Running in background...',
    renameTooltip: 'Rename',
    deleteTooltip: 'Delete',
    confirmDeleteBtn: 'Confirm delete',
    cancelBtn: 'Cancel',
    toggleSidebarTooltip: 'Toggle Sidebar (Ctrl+B)',
    toggleThemeTooltip: 'Switch Light / Dark theme',
    localFirstBadge: 'Local only · Public data',
    pluginsCount: (n) => `${n} plugins`,
    entitiesEdges: (nodes, edges) => `${nodes} entities · ${edges} links`,
    switchLangTooltip: 'Switch language (VI / EN)',
    integrationsBtn: 'Settings & MCP',
    dossierToggleBtn: (count) => `Dossier (${count})`,
    heroTitle: 'Start a search',
    heroLeadBeforeCode: 'Enter a name, school, company, phone number, ID, or paste a photo. Use ',
    heroLeadCode: '-keyword',
    heroLeadAfterCode: ' to filter out namesakes.',
    quickPrompts: [
      ['Academic profile & publications', 'Geoffrey Hinton, University of Toronto'],
      ['Software engineer & open-source work', 'Guido van Rossum, Python, Microsoft'],
      ['Domain & organization footprint', 'Example Research Lab, https://example.org'],
      ['Filter out namesakes with exclusions', 'Alex Chen, Stanford University, 2001-05-14, -actor'],
    ],
    clueTarget: 'Target',
    clueDob: 'DOB',
    clueOrg: 'Org',
    clueRelation: 'Related',
    clueExclude: 'Exclude',
    reasoningTraceTitle: (steps) => `Processing steps (${steps})`,
    pipelineTelemetryLabel: 'Processing',
    l2ShieldLabel: (rejected, total) => `Filtered ${rejected}/${total} off-target hits`,
    copyReportTooltip: 'Copy Markdown report',
    copiedToast: 'Copied to clipboard',
    coSteerTitle: 'Possible namesake, please confirm',
    excludeAction: (neg) => `Exclude "-${neg}"`,
    confirmTargetAction: 'Confirm match',
    pinnedBadge: 'Pinned',
    discoveredSourcesTitle: (n) => `Public sources (${n})`,
    matchScoreBadge: (score) => `Score ${score}`,
    pdfDeepBadge: 'PDF parsed',
    pageLabel: (p) => `Page ${p}`,
    inspectCitationBtn: 'Inspect',
    saveToDossierBtn: 'Save to Dossier',
    savedBadge: 'Saved',
    sourcePinnedToast: 'Source saved to Verified Dossier',
    sourceAlreadyPinnedToast: 'Source is already in Verified Dossier',
    suggestedDorksTitle: 'Suggested search queries',
    copyDorkTooltip: 'Copy query',
    streamStartLine: 'Searching and cross-checking public sources...',
    stoppedByUserMsg: 'Investigation stopped at your request.',
    streamErrorPrefix: 'Stream connection error',
    stopTooltip: 'Stop running investigation',
    sendTooltip: 'Send query (Enter)',
    composerPlaceholder:
      'Enter a name, school, phone, ID, or paste an image (Ctrl+V)...',
    addContextTooltip: 'Add context (Image, File, Map, URL)',
    attachImage: 'Attach Image (Vision OCR)',
    attachFile: 'Attach Text / CSV File',
    pickMapLocation: 'Pick Google Maps Location',
    insertPublicUrl: 'Insert Public URL',
    insertUrlPlaceholder: 'https://example.edu/public-list.pdf',
    insertUrlAddBtn: 'Insert',
    imageChipPrefix: 'Image',
    fileChipPrefix: 'File',
    mapChipPrefix: 'Geo',
    modelDefaultTag: 'Default',
    deepReactTooltip: 'Toggle Deep ReAct (Mirror Pivots + Deep PDF/Excel Reader)',
    shortcutsHint: 'Enter to send · Shift+Enter newline · Ctrl+K new session · Ctrl+B sidebar',
    tabDossier: (n) => `Dossier (${n})`,
    tabTimeline: (n) => `Timeline (${n})`,
    tabInspector: 'Inspector',
    redactPiiLabel: 'Redact PII on export',
    exportObsidianTitle: 'Export Obsidian Markdown (.md)',
    exportStixTitle: 'Export STIX 2.1 Threat Intel JSON',
    exportCsvTitle: 'Export CSV Table',
    dossierEmptyBeforeBold: 'No facts pinned to the ',
    dossierEmptyBold1: 'Verified Dossier',
    dossierEmptyMid: ' yet. Click ',
    dossierEmptyBold2: 'Pin to Dossier',
    dossierEmptyAfter: ' on any chat source or add an entry manually below.',
    dossierDuplicateNotice: 'This fact or source URL is already in the Verified Dossier.',
    dossierKeyPlaceholder: 'Field (e.g., Cohort, ID)',
    dossierValPlaceholder: 'Verified value...',
    dossierUrlPlaceholder: 'Source URL (optional)',
    addBtn: 'Add',
    saveBtn: 'Save',
    editTooltip: 'Edit',
    timelineEmpty: 'No timeline entries yet.',
    statusConflict: 'AGE CONFLICT',
    statusVerified: 'VERIFIED',
    statusCandidate: 'CANDIDATE',
    inspectorEmptyBeforeBold: 'Click ',
    inspectorEmptyBold: 'Inspect',
    inspectorEmptyAfter: ' on any source to check matching lines from PDF or web pages.',
    openOriginalTooltip: 'Open original page',
    matchScoreLabel: (s) => `Match score: ${s}`,
    indexedExcerptTitle: 'Indexed Excerpt',
    noSnippetFallback: 'No snippet available.',
    inspectDocLoading: 'Downloading and scanning PDF/Excel tables...',
    inspectDocBtn: 'Inspect PDF/Excel Document',
    inspectDocErrorFallback: 'Unable to parse this document.',
    scannedPdfNoticeBefore: 'This PDF appears to be a ',
    scannedPdfNoticeBold: 'scanned image',
    scannedPdfNoticeAfter:
      ' without a text layer. Paste a screenshot (Ctrl+V) in chat to read text from the image.',
    extractedLinesTitle: (n) => `Extracted Rows (${n})`,
    sheetRowLabel: (sheet, row) => `${sheet} · Row ${row}`,
    matchedTermsLabel: (terms) => `Matched: ${terms}`,
    hubTitle: 'Settings & Connections',
    hubTabKeys: 'API Keys',
    hubTabLocal: 'Local Host',
    hubTabPlugins: (n) => `Plugins (${n})`,
    hubTabPipeline: 'Pipeline',
    hubTabMcp: 'MCP & Extension',
    fernetNoticeBefore: 'API keys are ',
    fernetNoticeBold: 'encrypted locally',
    fernetNoticeAfter: ' in SQLite and rotate automatically on rate limits.',
    keyNamePlaceholder: 'Label (e.g., Gemini #1, Serper #1)',
    keySecretPlaceholder: 'Paste API key...',
    keyModelPlaceholder: 'Default model (optional)',
    addKeyBtn: '+ Add',
    noKeysEmpty: 'No API keys configured yet.',
    keyUsageLabel: (used, err) => `Uses: ${used} · Errors: ${err}`,
    disableBtn: 'Disable',
    enableBtn: 'Enable',
    deleteKeyTooltip: 'Delete Key',
    orchestrationModeLabel: 'Search & Processing Mode',
    modeAuto: 'Automatic (Gemini Pool + SearXNG ∥ ddgs)',
    modeGeminiPool: 'Prefer Gemini API Pool',
    modeOllamaLocal: 'Local Only (Ollama + SearXNG ∥ ddgs)',
    modeMetasearchOnly: 'Search Only (No AI calls)',
    ollamaHostLabel: 'Ollama Local Host',
    probeOllamaBtn: 'Check Ollama',
    ollamaScanning: 'Checking Ollama...',
    ollamaModelsResult: (models) => `Local models: ${models}`,
    ollamaNoModels: 'No models pulled',
    ollamaUnreachable: (url) => `Cannot reach Ollama at ${url}`,
    ollamaModelPlaceholder: 'Ollama model (e.g., qwen2.5:7b)',
    searxngLabel: 'SearXNG Local URL (runs alongside ddgs)',
    testSearxngBtn: 'Test SearXNG',
    searxngTesting: 'Checking SearXNG...',
    searxngOk: (count, engines) => `SearXNG OK (${count} sample hits${engines}), ready alongside ddgs.`,
    searxngFail: (url) => `Cannot reach SearXNG at ${url}. Run: cd searxng && docker compose up -d`,
    searxngHintPrefix: 'Start in 1 command: ',
    searxngHintOr: ' or ',
    saveLocalHostBtn: 'Save Settings',
    savedLocalHostMsg: 'Local host settings saved.',
    pluginsHeaderBefore: 'Active plugins from ',
    pluginsHeaderMid: ' and custom folder ',
    pluginsHeaderAfter: ':',
    pipelineHeader: 'Public source filtering and verification pipeline',
    pipelineManifestSummary: (sites, jsonApis, openCircuits) =>
      `Username scan: ${sites} sites (${jsonApis} verified JSON APIs) · Paused: ${openCircuits}`,
    pipelineValidBadge: 'MANIFEST VALID',
    pipelineInvalidBadge: 'MANIFEST ERROR',
    mcpHeader: 'Connect via MCP from Antigravity, Claude Code, Codex, or Cursor',
    testMcpBtn: 'Test MCP',
    mcpTestResult: (n, names) => `MCP OK (${n} tools): ${names}`,
    copiedBtn: 'Copied',
    copyBtn: 'Copy',
    extCardTitle: 'Chrome / Edge Extension',
    extCardBody:
      'Open chrome://extensions -> enable Developer mode -> Load unpacked -> select the extension/ folder. While browsing public pages, click the Dupin icon to save snippets into your Dossier.',
    mapTitle: 'Pick Location / Coordinates (Google Maps)',
    mapPlaceholder: 'Enter institution, address, or coordinates (e.g., MIT Cambridge, 42.3601, -71.0942)...',
    mapSearchBtn: 'Search',
    mapLockedCoords: (lat, lng) => `Locked coordinates ${lat}, ${lng}`,
    mapLocating: 'Resolving coordinates...',
    mapFoundCoords: (lat, lng) => `Resolved coordinates: ${lat}, ${lng}`,
    mapShownFallback: 'Displayed on Google Maps (keeping fallback coordinates).',
    mapShownSimple: 'Displayed on Google Maps.',
    mapCurrentCoords: (lat, lng) => `Current coordinates: ${lat}, ${lng}`,
    mapAttachBtn: 'Attach Coordinates',
    rejectReasons: {
      junk_url: 'Junk URL',
      negative_veto: 'Excluded',
      temporal_seniority_veto: 'Seniority mismatch',
      temporal_grade_age_veto: 'Grade/Age conflict',
      no_target_match: 'Off-target',
      low_score_pruned: 'Low score',
      user_rejected_source: 'User rejected',
      unverified_rotated_out: 'Rotated for fresh hits',
    },
  },
}
