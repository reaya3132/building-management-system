import api from './api'
import { extractErrorMessage } from './apiError'

/**
 * API layer for the reports checklist catalog — mirrors
 * backend/api/v1/endpoints/report_catalog.py. The checklist types come from the
 * server (defined in code there), so a new type needs no client change.
 */

export interface ChecklistType {
  key: string
  label: string
  /** Plural, for list headings, e.g. 'סוגי תיקיות'. */
  plural_label: string
  /** The system module the type belongs to (defined in server code), e.g. 'reports'. */
  module: string
  module_label: string
  /** Display color name of the module: blue, teal, violet, amber or rose. */
  module_color: string
  /** The current user may manage this type (update permission on its module). */
  can_manage: boolean
  /** The name cannot change after creation (folder types). */
  name_locked: boolean
  /** The type takes report defaults (primary assignee, reminder days, default assignees). */
  has_report_defaults: boolean
  /** The type whose items this type links to, managed here (report types -> folder types), or null. */
  links_to: string | null
}

/**
 * IAM resource types of the checklist modules (one per module, mirrors
 * CHECKLIST_MODULES in backend/models/checklist_item.py). The menu item and the
 * route show for a user with any of them; add a module's resource here too.
 */
export const CHECKLIST_RESOURCES = ['checklists_reports']

export interface CatalogUser {
  id: number
  full_name: string
}

/** An item on the other side of a folder type / report type link. */
export interface LinkedItem {
  id: number
  checklist_type: string
  name: string
  is_archived: boolean
}

export interface ChecklistItem {
  id: number
  checklist_type: string
  name: string
  description: string | null
  sort_order: number
  default_primary_assignee: CatalogUser | null
  default_reminder_days: number | null
  default_assignees: CatalogUser[]
  /** A report type's folder types, or a folder type's report types, by sort order. */
  linked_items: LinkedItem[]
  is_archived: boolean
  archived_at: string | null
  archived_by: CatalogUser | null
  created_at: string
  created_by: CatalogUser | null
}

export interface ChecklistItemInput {
  name: string
  description: string | null
  default_primary_assignee_id: number | null
  default_reminder_days: number | null
  default_assignee_ids: number[]
  /** The full set of linked items (only on a type with links_to). */
  linked_item_ids: number[]
}

const BASE = '/report-catalog'

export const reportCatalogApi = {
  types: () => api.get<ChecklistType[]>(`${BASE}/types`).then((r) => r.data),

  list: (checklistType: string, includeArchived: boolean) =>
    api
      .get<ChecklistItem[]>(`${BASE}/items`, { params: { checklist_type: checklistType, include_archived: includeArchived } })
      .then((r) => r.data),

  create: (checklistType: string, input: Partial<ChecklistItemInput>) =>
    api.post<ChecklistItem>(`${BASE}/items`, { checklist_type: checklistType, ...input }).then((r) => r.data),

  update: (id: number, input: Partial<ChecklistItemInput>) =>
    api.patch<ChecklistItem>(`${BASE}/items/${id}`, input).then((r) => r.data),

  reorder: (checklistType: string, itemIds: number[]) =>
    api.put(`${BASE}/order`, { checklist_type: checklistType, item_ids: itemIds }),

  archive: (id: number) => api.post<ChecklistItem>(`${BASE}/items/${id}/archive`).then((r) => r.data),

  /** Report types linked to a folder type; activeOnly = those a report can be created from. */
  folderReportTypes: (folderTypeId: number, activeOnly = true) =>
    api.get<ChecklistItem[]>(`${BASE}/items/${folderTypeId}/report-types`, { params: { active_only: activeOnly } })
      .then((r) => r.data),

  restore: (id: number) => api.post<ChecklistItem>(`${BASE}/items/${id}/restore`).then((r) => r.data),
}

const ERROR_CODES: Record<string, string> = {
  name_taken: 'כבר קיים פריט מסוג זה עם השם הזה (כולל פריטים בארכיון).',
  name_locked: 'לא ניתן לשנות שם של סוג תיקייה לאחר יצירתו.',
  defaults_not_allowed: 'ברירות מחדל לאחראים ולימי תזכורת אפשריות רק בסוג דוח.',
  inactive_user: 'אחד המשתמשים שנבחרו אינו פעיל.',
  unknown_type: 'סוג הצ׳קליסט אינו מוכר.',
  order_mismatch: 'הרשימה השתנתה בינתיים. יש לרענן ולנסות שוב.',
  already_archived: 'הפריט כבר בארכיון.',
  not_archived: 'הפריט אינו בארכיון.',
  links_not_allowed: 'לסוג זה אין שיוכים.',
  wrong_link_type: 'אחד הפריטים שנבחרו אינו מהסוג המתאים.',
  unknown_link_item: 'אחד הפריטים שנבחרו לא נמצא. יש לרענן ולנסות שוב.',
  cross_module_link: 'אפשר לשייך רק פריטים מאותו מודול.',
  archived_item: 'לא ניתן להוסיף שיוך לפריט שבארכיון.',
}

const STATUS_MESSAGES: Record<number, string> = {
  403: 'אין לך הרשאה לבצע פעולה זו.',
  404: 'הפריט לא נמצא.',
}

/** Hebrew text for an API error from the catalog endpoints. */
export function catalogErrorMessage(error: unknown, fallback: string): string {
  const response = (error as { response?: { status?: number; data?: { detail?: unknown } } })?.response
  const detail = response?.data?.detail
  if (detail && typeof detail === 'object' && !Array.isArray(detail)) {
    const { code } = detail as { code?: string }
    if (code && ERROR_CODES[code]) return ERROR_CODES[code]
  }
  if (response?.status && STATUS_MESSAGES[response.status]) return STATUS_MESSAGES[response.status]
  return extractErrorMessage(error, fallback)
}
