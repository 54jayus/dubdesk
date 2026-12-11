import type { components } from './schema'

type S = components['schemas']
export type Health = S['HealthOut']
export type SystemStatus = S['SystemStatus']
export type Backup = S['BackupOut']
export type AuthStatus = S['AuthStatus']
export type Engine = S['EngineOut']
export type Voice = S['VoiceOut']
/** package：交付包（整篇音频 + manifest.json 时间轴 + 字幕 + 分段音频），格式见 docs/export-format.md */
export type ExportFormat = 'wav' | 'mp3' | 'zip' | 'package'
export type VoiceReference = S['VoiceReferenceOut']
export type VoiceIn = S['VoiceIn']
export type VoicePatch = S['VoicePatch']
export type SegmentDraft = S['SegmentDraft']
export type PreprocessOut = S['PreprocessOut']
export type ProjectListItem = S['ProjectListItem']
export type Project = S['ProjectOut']
export type ProjectIn = S['ProjectIn']
export type ProjectPatch = S['ProjectPatch']
export type Group = S['GroupOut']
export type GroupDetail = S['GroupDetail']
export type GroupPatch = S['GroupPatch']
export type GroupGenerateOut = S['GroupGenerateOut']
export type GroupDictEntry = S['GroupDictEntryOut']
export type GroupDictEntryIn = S['GroupDictEntryIn']
export type GroupDictEntryPatch = S['GroupDictEntryPatch']
export type GroupDictApplyOut = S['GroupDictApplyOut']
export type GroupSuggestion = S['GroupSuggestion']
export type Segment = S['SegmentOut']
export type Role = S['RoleOut']
export type RoleIn = S['RoleIn']
export type RolePatch = S['RolePatch']
export type Kind = NonNullable<S['ProjectIn']['kind']>
export type SegmentPatch = S['SegmentPatch']
export type SegmentAudio = S['SegmentAudioOut']
export type Job = S['JobOut']
export type DictEntry = S['DictEntryOut']
export type DictEntryIn = S['DictEntryIn']
export type DictEntryPatch = S['DictEntryPatch']
export type Style = NonNullable<S['SegmentDraft']['style']>
export type Mode = NonNullable<S['ProjectIn']['mode']>
export type Subject = NonNullable<S['ProjectIn']['subject']>
export type McpSettings = S['McpSettings']
export type GeneralSettings = S['GeneralSettings']
export type GeneralPatch = S['GeneralPatch']
export type LlmProbeResult = S['LlmProbeResult']
export type SnapshotInfo = S['SnapshotInfo']
export type EntryKind = NonNullable<S['DictEntryIn']['kind']>

export const KIND_LABELS: Record<string, string> = { lecture: '讲课', drama: '情景剧' }

export const STYLE_LABELS: Record<string, string> = {
  explanation: '讲解',
  question: '提问',
  emphasis: '强调',
  example: '举例',
  reasoning: '推导',
  summary: '总结',
}

export type EmoMode = NonNullable<S['SegmentDraft']['emo_mode']>

/** 情绪向量各维，顺序与后端 EMOTION_KEYS、IndexTTS2 一致 */
export const EMOTIONS: { key: string; label: string }[] = [
  { key: 'happy', label: '高兴' },
  { key: 'angry', label: '生气' },
  { key: 'sad', label: '悲伤' },
  { key: 'afraid', label: '害怕' },
  { key: 'disgusted', label: '厌恶' },
  { key: 'melancholic', label: '低落' },
  { key: 'surprised', label: '惊讶' },
  { key: 'calm', label: '平静' },
]

export const EMO_MODE_LABELS: Record<EmoMode, string> = { style: '按风格', vector: '情绪向量', text: '文字描述' }
/** 片段没设强度时的默认值，与后端 DEFAULT_EMO_WEIGHT 一致 */
export const DEFAULT_EMO_WEIGHT: Record<EmoMode, number> = { style: 0.8, vector: 0.65, text: 0.65 }

/** 情绪向量的简短说明：「生气 0.7 · 惊讶 0.2」，只列大于 0 的几项，从大到小 */
export function emotionSummary(vector: number[] | null | undefined, limit = 3): string {
  return (vector ?? [])
    .map((v, i) => ({ v, label: EMOTIONS[i]?.label ?? '' }))
    .filter((x) => x.v > 0.005)
    .sort((a, b) => b.v - a.v)
    .slice(0, limit)
    .map((x) => `${x.label} ${x.v.toFixed(2).replace(/0$/, '')}`)
    .join(' · ')
}

export type RiskHint = S['RiskHint']
export type QCState = NonNullable<S['SegmentOut']['qc_state']>

export const QC_LABELS: Record<string, string> = {
  pass: '质检通过',
  retried: '重试后通过',
  review: '待确认',
  confirmed: '已确认',
  unchecked: '未回检',
}

/**
 * 需要人工试听的片段：回检未通过、没做回检、有多音字等风险提示，或 AI 锁定了系统没有提示的读音（警告以「试听：」开头）。
 * 已标为听过（qc_ack）的不算；改过还没重新生成的（audio_stale）先要重新生成，听旧音频没有意义，也不算。
 * 重新生成或换版本后 qc_ack 会清掉，新音频重新算作待听。
 */
export function needsListening(s: S['SegmentOut']): boolean {
  return (
    !!s.current_audio_id &&
    !s.qc_ack &&
    !s.audio_stale &&
    (s.qc_state === 'review' ||
      s.qc_state === 'unchecked' ||
      (s.hints?.length ?? 0) > 0 ||
      s.warnings.some((w) => w.startsWith('试听：')) ||
      (s.current_audio?.warnings ?? []).some((w) => w.startsWith('试听：')))
  )
}

/** 需要生成的片段：还没有音频，或改过之后音频已过时 */
export function needsGeneration(s: S['SegmentOut']): boolean {
  return !s.current_audio_id || !!s.audio_stale
}

export const STATUS_LABELS: Record<string, string> = {
  pending: '未生成',
  queued: '排队中',
  running: '生成中',
  done: '已生成',
  failed: '失败',
  completed: '已完成',
  cancelled: '已取消',
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

let onUnauthorized: () => void = () => {}
export function setUnauthorizedHandler(fn: () => void) {
  onUnauthorized = fn
}

const BASE = '/api/v1'

function detailMessage(data: unknown, fallback: string): string {
  if (data && typeof data === 'object' && 'detail' in data) {
    const d = (data as { detail: unknown }).detail
    if (typeof d === 'string') return d
    if (Array.isArray(d))
      return d.map((e: { loc?: unknown[]; msg?: string }) => `${(e.loc ?? []).slice(1).join('.')}: ${e.msg}`).join('；')
  }
  return fallback
}

async function raw(method: string, path: string, body?: unknown): Promise<Response> {
  const init: RequestInit = { method, credentials: 'same-origin', headers: {} }
  if (body instanceof FormData) {
    init.body = body
  } else if (body !== undefined) {
    init.body = JSON.stringify(body)
    ;(init.headers as Record<string, string>)['Content-Type'] = 'application/json'
  }
  const res = await fetch(BASE + path, init)
  if (!res.ok) {
    if (res.status === 401 && !path.startsWith('/auth/')) onUnauthorized()
    let data: unknown = null
    try {
      data = await res.json()
    } catch {
      /* 非 JSON 响应 */
    }
    throw new ApiError(res.status, detailMessage(data, `请求失败（${res.status}）`))
  }
  return res
}

async function req<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await raw(method, path, body)
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

async function download(method: string, path: string, fallbackName: string) {
  const res = await raw(method, path)
  const blob = await res.blob()
  const cd = res.headers.get('content-disposition') ?? ''
  const m = /filename\*=utf-8''([^;]+)/i.exec(cd) ?? /filename="?([^";]+)"?/i.exec(cd)
  const name = m ? decodeURIComponent(m[1]) : fallbackName
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = name
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 10_000)
}

const q = (params: Record<string, string | number | boolean>) => '?' + new URLSearchParams(Object.entries(params).map(([k, v]) => [k, String(v)])).toString()

export const api = {
  health: () => req<Health>('GET', '/health'),
  authStatus: () => req<AuthStatus>('GET', '/auth/status'),
  login: (token: string) => req<AuthStatus>('POST', '/auth/login', { token }),
  logout: () => req<AuthStatus>('POST', '/auth/logout'),
  engines: () => req<Engine[]>('GET', '/engines'),

  voices: {
    list: () => req<Voice[]>('GET', '/voices'),
    create: (body: VoiceIn) => req<Voice>('POST', '/voices', body),
    update: (id: number, body: VoicePatch) => req<Voice>('PATCH', `/voices/${id}`, body),
    remove: (id: number) => req<void>('DELETE', `/voices/${id}`),
    upload: (id: number, form: FormData) => req<VoiceReference>('POST', `/voices/${id}/references`, form),
    updateRef: (id: number, refId: number, body: Partial<Pick<VoiceReference, 'transcript' | 'is_default'>> & { style?: Style }) =>
      req<VoiceReference>('PATCH', `/voices/${id}/references/${refId}`, body),
    removeRef: (id: number, refId: number) => req<void>('DELETE', `/voices/${id}/references/${refId}`),
    refAudioUrl: (id: number, refId: number) => `${BASE}/voices/${id}/references/${refId}/audio`,
  },

  text: {
    /** groupId：文稿所在项目，叠加项目专用读音 */
    preprocess: (text: string, mode: Mode, use_llm: boolean, subject: Subject, kind: Kind = 'lecture', groupId: number | null = null) =>
      req<PreprocessOut>('POST', '/text/preprocess', { text, mode, use_llm, subject, kind, group_id: groupId }),
  },

  groups: {
    list: () => req<Group[]>('GET', '/groups'),
    create: (name: string) => req<Group>('POST', '/groups', { name }),
    /** 项目工作台：项目信息 + 按项目里的顺序排的文稿 + 汇总 */
    get: (id: number) => req<GroupDetail>('GET', `/groups/${id}`),
    rename: (id: number, name: string) => req<Group>('PATCH', `/groups/${id}`, { name }),
    /** 改简介、默认设置等；只改传了的项 */
    update: (id: number, body: GroupPatch) => req<Group>('PATCH', `/groups/${id}`, body),
    reorder: (id: number, project_ids: number[]) => req<GroupDetail>('PUT', `/groups/${id}/order`, { project_ids }),
    /** 一键生成：每篇只生成没生成和待重新生成的片段，没法生成的跳过并说明原因 */
    generate: (id: number) => req<GroupGenerateOut>('POST', `/groups/${id}/generate`),
    /** 项目交付包：每篇一个交付包目录 + 整片音频、字幕和 project.json；gapMs 是整片里篇与篇之间的空白 */
    export: (id: number, name: string, gapMs = 1000) =>
      download('POST', `/groups/${id}/export${q({ gap_ms: gapMs })}`, `${name}_项目交付包.zip`),
    roles: (id: number) => req<Role[]>('GET', `/groups/${id}/roles`),
    createRole: (id: number, body: RoleIn) => req<Role>('POST', `/groups/${id}/roles`, body),
    updateRole: (id: number, roleId: number, body: RolePatch) => req<Role>('PATCH', `/groups/${id}/roles/${roleId}`, body),
    removeRole: (id: number, roleId: number) => req<void>('DELETE', `/groups/${id}/roles/${roleId}`),
    /** 项目专用读音：只在本项目生效，同一个词优先于全局词典 */
    dictionary: (id: number) => req<GroupDictEntry[]>('GET', `/groups/${id}/dictionary`),
    addEntry: (id: number, body: GroupDictEntryIn) => req<GroupDictEntry>('POST', `/groups/${id}/dictionary`, body),
    updateEntry: (id: number, entryId: number, body: GroupDictEntryPatch) =>
      req<GroupDictEntry>('PATCH', `/groups/${id}/dictionary/${entryId}`, body),
    removeEntry: (id: number, entryId: number) => req<void>('DELETE', `/groups/${id}/dictionary/${entryId}`),
    /** 按项目读音重新标注已有片段（只动原文含这些词的），变了的片段待重新生成 */
    applyDictionary: (id: number) => req<GroupDictApplyOut>('POST', `/groups/${id}/dictionary/apply`),
    remove: (id: number) => req<void>('DELETE', `/groups/${id}`),
    suggestions: () => req<GroupSuggestion[]>('GET', '/groups/suggestions'),
  },

  projects: {
    list: () => req<ProjectListItem[]>('GET', '/projects'),
    /** 批量移到项目（groupId 为 null 移出项目），返回更新后的项目列表 */
    move: (project_ids: number[], group_id: number | null) => req<Group[]>('POST', '/projects/move', { project_ids, group_id }),
    get: (id: number) => req<Project>('GET', `/projects/${id}`),
    create: (body: ProjectIn) => req<Project>('POST', '/projects', body),
    update: (id: number, body: ProjectPatch) => req<Project>('PATCH', `/projects/${id}`, body),
    remove: (id: number) => req<void>('DELETE', `/projects/${id}`),
    restoreSegments: (id: number) => req<Project>('POST', `/projects/${id}/segments/restore`),
    replaceSegments: (id: number, segments: SegmentDraft[]) => req<Project>('PUT', `/projects/${id}/segments`, { segments }),
    generate: (id: number, segment_ids: number[] | null = null, force = false) =>
      req<Job>('POST', `/projects/${id}/generate`, { segment_ids, force }),
    jobs: (id: number) => req<Job[]>('GET', `/projects/${id}/jobs${q({ limit: 5 })}`),
    roles: (id: number) => req<Role[]>('GET', `/projects/${id}/roles`),
    createRole: (id: number, body: RoleIn) => req<Role>('POST', `/projects/${id}/roles`, body),
    updateRole: (id: number, roleId: number, body: RolePatch) => req<Role>('PATCH', `/projects/${id}/roles/${roleId}`, body),
    removeRole: (id: number, roleId: number) => req<void>('DELETE', `/projects/${id}/roles/${roleId}`),
    export: (id: number, format: ExportFormat, title: string) =>
      download(
        'POST',
        `/projects/${id}/export${q({ format })}`,
        format === 'package' ? `${title}_交付包.zip` : `${title}.${format}`,
      ),
  },

  segments: {
    update: (id: number, body: SegmentPatch) => req<Segment>('PATCH', `/segments/${id}`, body),
    regenerate: (id: number) => req<Job>('POST', `/segments/${id}/regenerate`),
    versions: (id: number) => req<SegmentAudio[]>('GET', `/segments/${id}/versions`),
    selectVersion: (id: number, audioId: number) => req<Segment>('POST', `/segments/${id}/versions/${audioId}/select`),
  },

  jobs: {
    get: (id: number) => req<Job>('GET', `/jobs/${id}`),
    cancel: (id: number) => req<Job>('POST', `/jobs/${id}/cancel`),
  },

  audioUrl: (audioId: number) => `${BASE}/audio/${audioId}`,

  system: {
    status: () => req<SystemStatus>('GET', '/system/status'),
    backups: () => req<Backup[]>('GET', '/system/backups'),
    createBackup: (include_audio: boolean) => req<Backup>('POST', '/system/backups', { include_audio }),
    deleteBackup: (name: string) => req<void>('DELETE', `/system/backups/${encodeURIComponent(name)}`),
    // 备份可能很大，直接用链接下载（登录 Cookie 随请求发送），不经过内存
    backupUrl: (name: string) => `${BASE}/system/backups/${encodeURIComponent(name)}`,
  },

  settings: {
    mcp: () => req<McpSettings>('GET', '/settings/mcp'),
    setMcp: (enabled: boolean) => req<McpSettings>('PATCH', '/settings/mcp', { enabled }),
    regenerateMcpToken: () => req<McpSettings>('POST', '/settings/mcp/token'),
    general: () => req<GeneralSettings>('GET', '/settings/general'),
    setGeneral: (body: GeneralPatch) => req<GeneralSettings>('PATCH', '/settings/general', body),
    changeAccessToken: (current: string, next: string) => req<void>('POST', '/settings/access-token', { current, new: next }),
    llmModels: (base_url: string, api_key: string | null, model = '') =>
      req<LlmProbeResult>('POST', '/settings/llm/models', { base_url, api_key, model }),
    llmTest: (base_url: string, api_key: string | null, model: string) =>
      req<LlmProbeResult>('POST', '/settings/llm/test', { base_url, api_key, model }),
  },

  dictionary: {
    list: (search = '') => req<DictEntry[]>('GET', `/dictionary${q({ q: search })}`),
    create: (body: DictEntryIn) => req<DictEntry>('POST', '/dictionary', body),
    update: (id: number, body: DictEntryPatch) => req<DictEntry>('PATCH', `/dictionary/${id}`, body),
    remove: (id: number) => req<void>('DELETE', `/dictionary/${id}`),
    import: (entries: DictEntryIn[], overwrite: boolean) =>
      req<{ imported: number; errors: string[] }>('POST', '/dictionary/import', { entries, overwrite }),
    export: () => download('GET', '/dictionary/export', 'pronunciation.json'),
  },
}

export function errorMessage(e: unknown): string {
  if (e instanceof Error) return e.message
  return String(e)
}
