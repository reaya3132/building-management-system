import { useSelector } from 'react-redux'
import api from './api'
import { extractErrorMessage } from './apiError'
import type { RootState } from '../store'
import { NO_PROJECT_ROLES } from '../store/slices/permissionsSlice'

/**
 * API layer for the reports module (דוחות): report folders and periodic reports.
 * Mirrors backend/api/v1/endpoints/report_folders.py and periodic_reports.py. The server
 * enforces every business rule; the client only reflects them (e.g. disabled buildings
 * come from /report-options, not from a client-side check).
 */

// ── access ─────────────────────────────────────────────────────────────────────

/** IAM resource of the module's temporary global permission (read = view, update = manage). */
export const REPORTS_RESOURCE = 'report_folder'
/** IAM project role that manages the folders and reports of its project. */
export const PROJECT_MANAGER_ROLE = 'ProjectManager'

export interface ReportsAccess {
  /** May open the module at all (menu item and route). */
  canEnter: boolean
  canView: (projectId: number) => boolean
  canManage: (projectId: number) => boolean
}

/** Mirrors backend/services/report_access.py with the permissions the client already loads. */
export function useReportsAccess(): ReportsAccess {
  const me = useSelector((s: RootState) => s.auth.me)
  const permissions = useSelector((s: RootState) => s.permissions.permissions)
  const projectRoles = useSelector((s: RootState) => s.permissions.projectRoles ?? NO_PROJECT_ROLES)
  const role: string | undefined = me?.role   // the server also has SuperAdmin
  const isAdmin = role === 'Admin' || role === 'SuperAdmin'
  const has = (action: string) => permissions.some((p) => p.resource_type === REPORTS_RESOURCE && p.action === action)
  const manageAll = isAdmin || has('update')
  const viewAll = manageAll || has('read')
  const managed = new Set(projectRoles.filter((r) => r.role === PROJECT_MANAGER_ROLE).map((r) => Number(r.project_id)))
  return {
    canEnter: viewAll || managed.size > 0,
    canView: (id) => viewAll || managed.has(id),
    canManage: (id) => manageAll || managed.has(id),
  }
}

// ── types ──────────────────────────────────────────────────────────────────────

export interface RefUser {
  id: number
  full_name: string
}

export interface ReportProject {
  id: number
  name: string
  is_active: boolean
}

export interface FolderBuilding {
  id: number
  name: string
}

export interface ReportFolder {
  id: number
  project_id: number
  name: string
  folder_type: { id: number; name: string; is_archived: boolean }
  /** Linked buildings by building name; shown under the name, never part of it. */
  buildings: FolderBuilding[]
  is_archived: boolean
  archived_at: string | null
  archived_by: RefUser | null
  created_at: string
  created_by: RefUser | null
  /** True on a create that found an identical archived folder and restored it. */
  restored_existing: boolean
}

export interface FolderTypeOption {
  id: number
  name: string
  description: string | null
}

export interface FolderInput {
  folder_type_item_id?: number
  /** Empty or missing on create = the folder type's name. */
  name?: string | null
  building_ids?: number[]
}

export type LifecycleState = 'preparation' | 'active' | 'inactive'
export type ReportState = LifecycleState | 'archived'
export type PeriodicityUnit = 'day' | 'week' | 'month'
export type ValidityColor = 'gray' | 'green' | 'yellow' | 'red'
export type StartOption = 'today' | 'date' | 'previous_end'

export interface Periodicity {
  value: number
  unit: PeriodicityUnit
}

export interface ReportCycle {
  id: number
  cycle_no: number
  start_date: string | null
  end_date: string | null
  periodicity: Periodicity | null
  supplier_id: number | null
  primary_assignee: RefUser | null
  assignees: RefUser[]
  is_current: boolean
  created_at: string
  created_by: RefUser | null
}

export interface PeriodicReport {
  id: number
  project_id: number
  folder_id: number
  name: string
  description: string | null
  details: string | null
  report_type: { id: number; name: string; is_archived: boolean }
  building: FolderBuilding | null
  lifecycle_state: LifecycleState
  periodicity: Periodicity | null
  reminder_days: number | null
  primary_assignee: RefUser | null
  assignees: RefUser[]
  current_cycle: ReportCycle | null
  validity_color: ValidityColor | null
  is_archived: boolean
  archived_at: string | null
  archived_by: RefUser | null
  archive_source: 'self' | 'folder' | null
  tracking_stopped_at: string | null
  tracking_stopped_by: RefUser | null
  activated_at: string | null
  activated_by: RefUser | null
  /** The folder is archived: view only. */
  read_only: boolean
  created_at: string
  created_by: RefUser | null
}

export interface ExistingReport {
  report_id: number
  state: ReportState
}

export interface BuildingOption {
  /** null = the single no-building slot of a folder without buildings. */
  id: number | null
  name: string | null
  available: boolean
  existing: ExistingReport | null
}

export interface ReportTypeOption {
  report_type: { id: number; name: string; is_archived: boolean }
  buildings: BuildingOption[]
}

export interface ReportConflict {
  report_type_item_id: number
  building_id: number | null
  existing: ExistingReport
}

export interface ReportInput {
  name?: string
  description?: string | null
  details?: string | null
  periodicity?: Periodicity | null
  reminder_days?: number | null
  primary_assignee_id?: number | null
  assignee_ids?: number[]
}

export interface CycleInput {
  start_date?: string | null
  end_date?: string | null
  primary_assignee_id?: number | null
  assignee_ids?: number[]
}

export interface HistoryEntry {
  id: number
  action: string
  user_id: number | null
  user_name: string | null
  details: Record<string, unknown> | null
  created_at: string
}

// ── calls ──────────────────────────────────────────────────────────────────────

const folderBase = (projectId: number) => `/projects/${projectId}/report-folders`
const reportBase = (projectId: number) => `/projects/${projectId}/periodic-reports`

export const reportFoldersApi = {
  projects: (includeArchived = false) =>
    api.get<ReportProject[]>('/report-folders/projects', { params: { include_archived: includeArchived } })
      .then((r) => r.data),
  list: (projectId: number, archived: boolean) =>
    api.get<ReportFolder[]>(folderBase(projectId), { params: { archived } }).then((r) => r.data),
  get: (projectId: number, folderId: number) =>
    api.get<ReportFolder>(`${folderBase(projectId)}/${folderId}`).then((r) => r.data),
  folderTypes: (projectId: number) =>
    api.get<FolderTypeOption[]>(`${folderBase(projectId)}/folder-types`).then((r) => r.data),
  buildings: (projectId: number) =>
    api.get<FolderBuilding[]>(`${folderBase(projectId)}/buildings`).then((r) => r.data),
  create: (projectId: number, input: FolderInput) =>
    api.post<ReportFolder>(folderBase(projectId), input).then((r) => r.data),
  update: (projectId: number, folderId: number, input: FolderInput) =>
    api.put<ReportFolder>(`${folderBase(projectId)}/${folderId}`, input).then((r) => r.data),
  archive: (projectId: number, folderId: number) =>
    api.post<ReportFolder>(`${folderBase(projectId)}/${folderId}/archive`).then((r) => r.data),
  restore: (projectId: number, folderId: number) =>
    api.post<ReportFolder>(`${folderBase(projectId)}/${folderId}/restore`).then((r) => r.data),
  history: (projectId: number, folderId: number) =>
    api.get<HistoryEntry[]>(`${folderBase(projectId)}/${folderId}/history`).then((r) => r.data),
}

export const periodicReportsApi = {
  options: (projectId: number, folderId: number) =>
    api.get<ReportTypeOption[]>(`${folderBase(projectId)}/${folderId}/report-options`).then((r) => r.data),
  list: (projectId: number, folderId: number, archived: boolean) =>
    api.get<PeriodicReport[]>(`${folderBase(projectId)}/${folderId}/reports`, { params: { archived } })
      .then((r) => r.data),
  create: (projectId: number, folderId: number, items: { report_type_item_id: number; building_ids: number[] }[]) =>
    api.post<PeriodicReport[]>(`${folderBase(projectId)}/${folderId}/reports`, { items }).then((r) => r.data),
  get: (projectId: number, reportId: number) =>
    api.get<PeriodicReport>(`${reportBase(projectId)}/${reportId}`).then((r) => r.data),
  update: (projectId: number, reportId: number, input: ReportInput) =>
    api.put<PeriodicReport>(`${reportBase(projectId)}/${reportId}`, input).then((r) => r.data),
  remove: (projectId: number, reportId: number) => api.delete(`${reportBase(projectId)}/${reportId}`),
  completeSetup: (projectId: number, reportId: number, startDate: string | null) =>
    api.post<PeriodicReport>(`${reportBase(projectId)}/${reportId}/complete-setup`,
      startDate ? { start_date: startDate } : {}).then((r) => r.data),
  archive: (projectId: number, reportId: number) =>
    api.post<PeriodicReport>(`${reportBase(projectId)}/${reportId}/archive`).then((r) => r.data),
  restore: (projectId: number, reportId: number) =>
    api.post<PeriodicReport>(`${reportBase(projectId)}/${reportId}/restore`).then((r) => r.data),
  stopTracking: (projectId: number, reportId: number) =>
    api.post<PeriodicReport>(`${reportBase(projectId)}/${reportId}/stop-tracking`).then((r) => r.data),
  resumeTracking: (projectId: number, reportId: number,
    body: { mode: 'new_cycle' | 'reopen'; start_option?: StartOption; start_date?: string; end_date?: string }) =>
    api.post<PeriodicReport>(`${reportBase(projectId)}/${reportId}/resume-tracking`, body).then((r) => r.data),
  cycles: (projectId: number, reportId: number) =>
    api.get<ReportCycle[]>(`${reportBase(projectId)}/${reportId}/cycles`).then((r) => r.data),
  createCycle: (projectId: number, reportId: number, body: { start_option: StartOption; start_date?: string }) =>
    api.post<ReportCycle>(`${reportBase(projectId)}/${reportId}/cycles`, body).then((r) => r.data),
  updateCycle: (projectId: number, reportId: number, cycleId: number, input: CycleInput) =>
    api.put<ReportCycle>(`${reportBase(projectId)}/${reportId}/cycles/${cycleId}`, input).then((r) => r.data),
  history: (projectId: number, reportId: number) =>
    api.get<HistoryEntry[]>(`${reportBase(projectId)}/${reportId}/history`).then((r) => r.data),
}

// ── all-reports view (spec section 9.6) ────────────────────────────────────────

/** Display-only validity bucket, computed by the server from the current cycle. */
export type ValidityBucket = 'expired' | 'due_soon' | 'valid' | 'preparation' | 'no_end_date'
export type BucketCounts = Record<ValidityBucket, number>
export type OverviewSort = 'end_date' | '-end_date' | 'name'

export interface NamedRef {
  id: number
  name: string
}

export interface OverviewRow {
  id: number
  name: string
  report_type: NamedRef
  project: NamedRef
  building: NamedRef | null
  folder: NamedRef
  lifecycle_state: ReportState
  tracking_stopped: boolean
  cycle_start_date: string | null
  cycle_end_date: string | null
  bucket: ValidityBucket | null
  days_to_end: number | null
  periodicity_value: number | null
  periodicity_unit: PeriodicityUnit | null
  cycle_count: number
}

export interface OverviewPage {
  items: OverviewRow[]
  total: number
  page: number
  page_size: number
  counts: BucketCounts
  /** Filter choices: report types of the visible reports. */
  report_types: NamedRef[]
  /** Filter choices: buildings of the visible reports (within the project filter). */
  buildings: NamedRef[]
}

export interface OverviewQuery {
  project_id?: number
  report_type_item_id?: number
  folder_id?: number
  building_id?: number
  state?: ReportState
  bucket?: ValidityBucket
  end_from?: string
  end_to?: string
  q?: string
  sort?: OverviewSort
  page?: number
  page_size?: number
}

export interface ProjectSummary {
  id: number
  name: string
  is_active: boolean
  folder_count: number
  report_count: number
  counts: BucketCounts
}

export const overviewApi = {
  reports: (query: OverviewQuery) =>
    api.get<OverviewPage>('/report-folders/reports', { params: query }).then((r) => r.data),
  projects: (includeArchived = false) =>
    api.get<ProjectSummary[]>('/report-folders/projects/summary', { params: { include_archived: includeArchived } })
      .then((r) => r.data),
}

/** Bucket labels; the order is the order of the summary cards. "due_soon" = inside the reminder window. */
export const BUCKET_LABELS: Record<ValidityBucket, string> = {
  expired: 'פג תוקף',
  due_soon: 'מתוזמנים',
  valid: 'בתוקף',
  preparation: 'בהכנה',
  no_end_date: 'ללא תאריך סיום',
}

/** "בעוד 6 ימים" / "היום" / "לפני 3 ימים". */
export function daysLabel(days: number | null): string {
  if (days === null) return ''
  if (days === 0) return 'היום'
  const n = Math.abs(days)
  const word = n === 1 ? 'יום אחד' : `${n} ימים`
  return days > 0 ? `בעוד ${word}` : `לפני ${word}`
}

// ── labels ─────────────────────────────────────────────────────────────────────

export const STATE_LABELS: Record<ReportState, string> = {
  preparation: 'בהכנה',
  active: 'פעיל',
  inactive: 'לא פעיל',
  archived: 'בארכיון',
}

/** Why a building cannot be chosen, by the state of the existing report of that type. */
export const BLOCKED_REASONS: Record<ReportState, string> = {
  preparation: 'כבר קיים דוח מסוג זה עבור הכתובת',
  active: 'כבר קיים דוח מסוג זה עבור הכתובת',
  inactive: 'קיים דוח לא פעיל מסוג זה עבור הכתובת',
  archived: 'קיים דוח בארכיון מסוג זה עבור הכתובת',
}

const UNIT_LABELS: Record<PeriodicityUnit, [string, string]> = {
  day: ['יום', 'ימים'],
  week: ['שבוע', 'שבועות'],
  month: ['חודש', 'חודשים'],
}

export const UNIT_OPTIONS: { value: PeriodicityUnit; label: string }[] = [
  { value: 'day', label: 'ימים' },
  { value: 'week', label: 'שבועות' },
  { value: 'month', label: 'חודשים' },
]

export function periodicityLabel(p: Periodicity | null): string {
  if (!p) return 'ללא מחזוריות'
  const [one, many] = UNIT_LABELS[p.unit]
  return p.value === 1 ? `כל ${one}` : `כל ${p.value} ${many}`
}

export function reportState(r: { is_archived: boolean; lifecycle_state: LifecycleState }): ReportState {
  return r.is_archived ? 'archived' : r.lifecycle_state
}

const dateFormatter = new Intl.DateTimeFormat('he-IL', { day: '2-digit', month: '2-digit', year: 'numeric' })

/** "YYYY-MM-DD" (a business date) as dd.mm.yyyy, without time-zone shifts. */
export function formatDate(value: string | null): string {
  if (!value) return '—'
  const [y, m, d] = value.slice(0, 10).split('-').map(Number)
  return dateFormatter.format(new Date(y, m - 1, d))
}

export function formatDateTime(value: string | null): string {
  if (!value) return '—'
  return new Date(value).toLocaleString('he-IL', { dateStyle: 'short', timeStyle: 'short' })
}

// ── errors ─────────────────────────────────────────────────────────────────────

const ERROR_CODES: Record<string, string> = {
  forbidden: 'אין לך הרשאה לבצע פעולה זו.',
  project_not_parent: 'אפשר לנהל תיקיות דוחות רק בפרויקט ראשי.',
  project_archived: 'הפרויקט בארכיון.',
  blank_name: 'השם אינו יכול להיות ריק.',
  name_too_long: 'השם ארוך מדי.',
  unknown_folder_type: 'סוג התיקייה לא נמצא. יש לרענן ולנסות שוב.',
  wrong_folder_type: 'הפריט שנבחר אינו סוג תיקייה.',
  archived_folder_type: 'סוג התיקייה בארכיון.',
  unknown_building: 'אחד הבניינים לא נמצא. יש לרענן ולנסות שוב.',
  building_not_in_project: 'אחד הבניינים אינו שייך לפרויקט.',
  duplicate_building: 'בניין נבחר יותר מפעם אחת.',
  duplicate_folder: 'כבר קיימת בפרויקט תיקייה עם אותו שם ואותם בניינים.',
  folder_archived: 'התיקייה בארכיון. יש לשחזר קודם את התיקייה.',
  already_archived: 'הפריט כבר בארכיון.',
  not_archived: 'הפריט אינו בארכיון.',
  report_conflicts: 'לא נוצר אף דוח: לחלק מהכתובות שנבחרו כבר קיים דוח מאותו סוג.',
  building_required: 'יש לבחור לפחות כתובת אחת: לתיקייה יש בניינים.',
  building_not_in_folder: 'אחת הכתובות אינה משויכת לתיקייה.',
  folder_has_no_buildings: 'לתיקייה אין בניינים.',
  duplicate_report_type: 'סוג דוח נבחר יותר מפעם אחת.',
  unknown_report_type: 'סוג הדוח לא נמצא. יש לרענן ולנסות שוב.',
  wrong_report_type: 'הפריט שנבחר אינו סוג דוח.',
  archived_report_type: 'סוג הדוח בארכיון.',
  report_type_not_linked: 'סוג הדוח אינו משויך לסוג התיקייה.',
  report_archived: 'הדוח בארכיון. יש לשחזר אותו קודם.',
  periodicity_required: 'בדוח פעיל אפשר לשנות מחזוריות אך לא להסיר אותה.',
  report_inactive: 'לדוח לא פעיל אין מחזוריות.',
  assignee_overlap: 'משתמש אינו יכול להיות גם אחראי ראשי וגם אחראי נוסף.',
  inactive_user: 'אחד המשתמשים שנבחרו אינו פעיל.',
  not_in_preparation: 'הפעולה אפשרית רק לדוח בהכנה.',
  start_date_required: 'יש להזין תאריך התחלה.',
  not_active: 'הפעולה אפשרית רק לדוח פעיל.',
  already_stopped: 'המעקב כבר הופסק.',
  not_stopped: 'המעקב אינו מופסק.',
  tracking_stopped: 'המעקב מופסק. יש לחדש אותו כדי לפתוח מחזור חדש.',
  end_date_required: 'יש להזין תאריך סיום. רק הפסקת מעקב מסירה אותו.',
  no_end_date: 'למחזור הזה אין תאריך סיום.',
  end_before_start: 'תאריך הסיום אינו יכול להיות לפני תאריך ההתחלה.',
  no_previous_end_date: 'למחזור הקודם אין תאריך סיום. יש לבחור היום או תאריך.',
  historical_cycle: 'אפשר לערוך רק את המחזור הנוכחי.',
  no_cycle: 'לדוח אין מחזור.',
}

const STATUS_MESSAGES: Record<number, string> = {
  403: 'אין לך הרשאה לבצע פעולה זו.',
  404: 'הפריט לא נמצא. ייתכן שנמחק או שאינו זמין.',
}

export function errorCode(error: unknown): string | null {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  return detail && typeof detail === 'object' && !Array.isArray(detail) ? (detail as { code?: string }).code ?? null : null
}

/** The conflicts of a refused multi-create (409 report_conflicts), or []. */
export function reportConflicts(error: unknown): ReportConflict[] {
  const detail = (error as { response?: { data?: { detail?: { conflicts?: ReportConflict[] } } } })
    ?.response?.data?.detail
  return Array.isArray(detail?.conflicts) ? detail.conflicts : []
}

/** Hebrew text for an API error of the reports module. */
export function reportsErrorMessage(error: unknown, fallback: string): string {
  const code = errorCode(error)
  if (code && ERROR_CODES[code]) return ERROR_CODES[code]
  const status = (error as { response?: { status?: number } })?.response?.status
  if (status && STATUS_MESSAGES[status]) return STATUS_MESSAGES[status]
  return extractErrorMessage(error, fallback)
}
