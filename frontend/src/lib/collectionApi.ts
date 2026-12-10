import api from './api'
import type { TaskAttachmentType } from '../pages/TaskCalendar'

/**
 * API layer for the collection (גבייה) module — mirrors
 * backend/api/v1/endpoints/collection_tasks.py and schemas/collection_task.py.
 * Amounts are ILS decimals serialized by the server as strings; they are kept
 * as strings here and only formatted for display, so no float rounding occurs.
 */

export type CollectionType = 'single' | 'ledger'
export type CollectionStatus = 'open' | 'in_progress' | 'closed'
export type ArchivedFilter = 'false' | 'true' | 'all'

export interface CollectionUserBrief {
  id: number
  full_name: string
  avatar_url?: string | null
}

export interface CollectionProjectBrief {
  id: number
  name: string
  relation_project?: number | null
  parent_name?: string | null
}

export interface CollectionProjectOption {
  id: number
  name: string
  relation_project?: number | null
  is_parent_project: boolean
  /** False only for an inactive parent shown to group its active sub-projects. */
  is_active: boolean
}

export interface CollectionAdjustment extends CollectionVatFields {
  id: number
  /** Signed: > 0 an addition, < 0 a reduction (`gross_amount` keeps the sign). */
  amount: string
  note?: string | null
  created_by?: CollectionUserBrief | null
  created_at: string
}

/**
 * VAT of one amount, computed by the server (backend/services/vat.py).
 * `vat_included`/`vat_rate` null = saved before VAT support: no breakdown
 * (`net_amount`/`vat_amount` null) and `gross_amount` = the amount as stored.
 */
export interface CollectionVatFields {
  vat_included: boolean | null
  /** The rate frozen with the amount, e.g. "0.1800". */
  vat_rate: string | null
  net_amount: string | null
  vat_amount: string | null
  /** The amount to pay. */
  gross_amount: string
}

export interface CollectionLedgerItem extends CollectionVatFields {
  id: number
  subject: string
  amount: string
  sort_order: number
  created_by_user_id: number
  updated_by_user_id?: number | null
  created_at: string
  updated_at: string
  archived_at?: string | null
  archived_by_user_id?: number | null
}

export interface CollectionTaskListItem {
  id: number
  title: string
  status: CollectionStatus
  collection_type: CollectionType
  /** First day of the billing month, YYYY-MM-DD. */
  billing_month: string
  project: CollectionProjectBrief
  assignees: CollectionUserBrief[]
  total_amount: string
  is_archived: boolean
  unread_messages_count: number
  created_at: string
  updated_at: string
}

export interface CollectionTaskDetail extends CollectionTaskListItem {
  description?: string | null
  /** The task chat has at least one message (marker on the chat tab). */
  has_messages?: boolean
  initial_amount?: string | null
  /** `single`: VAT of the initial amount only (adjustments never carry VAT). */
  initial_vat?: CollectionVatFields | null
  /** `ledger`: totals of the active items; null when any item has no known VAT. */
  total_net_amount?: string | null
  total_vat_amount?: string | null
  adjustments: CollectionAdjustment[]
  ledger_items: CollectionLedgerItem[]
  attachments: TaskAttachmentType[]
  created_by_user_id?: number | null
  completed_at?: string | null
  archived_at?: string | null
}

export interface CollectionTaskPage {
  items: CollectionTaskListItem[]
  total: number
  page: number
  page_size: number
}

export interface CollectionStatusSummary {
  count: number
  total_amount: string
}

export interface CollectionSummary {
  by_status: Record<CollectionStatus, CollectionStatusSummary>
  count: number
  total_amount: string
}

export interface CollectionUnreadSummary {
  total_unread: number
  task_count: number
}

export interface CollectionAuditEntry {
  id: number
  action: string
  user_id?: number | null
  user_name?: string | null
  details?: Record<string, unknown> | null
  created_at: string
}

export interface CollectionAuditPage {
  items: CollectionAuditEntry[]
  total: number
  page: number
  page_size: number
}

export interface CollectionMonthCount {
  /** First day of the month, YYYY-MM-DD. */
  month: string
  /** Tasks in the month that are not closed (open + in progress). */
  count: number
}

export interface StatementLine {
  subject: string
  amount: string
  /** The ledger item the line came from (its frozen VAT rate is used), or null for a new line. */
  item_id?: number | null
  /** Omitted: the item's own choice (a new line: included). */
  vat_included?: boolean | null
}

export interface CollectionListFilters {
  /** Billing month, YYYY-MM (required by the server). */
  month: string
  status?: CollectionStatus[]
  project_id?: number | null
  collection_type?: CollectionType | null
  /** Honoured by the server for Admins only. */
  assignee_id?: number | null
  archived?: ArchivedFilter
  search?: string
}

export interface LedgerItemInput {
  subject: string
  amount: string
  /** Omitted on create = VAT included. The rate is never sent: the server freezes it. */
  vat_included?: boolean
  sort_order?: number
}

export interface CollectionTaskCreateInput {
  title: string
  description?: string | null
  collection_type: CollectionType
  project_id: number
  billing_month: string
  assignee_ids: number[]
  initial_amount?: string
  /** `single` only; omitted = VAT included. */
  initial_vat_included?: boolean
  items?: LedgerItemInput[]
}

export interface CollectionTaskUpdateInput {
  title?: string
  description?: string | null
  project_id?: number
  assignee_ids?: number[]
}

/** Drops empty optional filters so the query string only carries real ones. */
function listParams(filters: CollectionListFilters) {
  const params = new URLSearchParams({ month: filters.month })
  filters.status?.forEach((s) => params.append('status', s))
  if (filters.project_id != null) params.set('project_id', String(filters.project_id))
  if (filters.collection_type) params.set('collection_type', filters.collection_type)
  if (filters.assignee_id != null) params.set('assignee_id', String(filters.assignee_id))
  if (filters.archived) params.set('archived', filters.archived)
  if (filters.search?.trim()) params.set('search', filters.search.trim())
  return params
}

const BASE = '/collection-tasks'

export const CollectionAPI = {
  async list(filters: CollectionListFilters, page = 1, pageSize = 50): Promise<CollectionTaskPage> {
    const params = listParams(filters)
    params.set('page', String(page))
    params.set('page_size', String(pageSize))
    const { data } = await api.get<CollectionTaskPage>(`${BASE}/`, { params })
    return data
  },

  async summary(filters: CollectionListFilters): Promise<CollectionSummary> {
    const { data } = await api.get<CollectionSummary>(`${BASE}/summary`, { params: listParams(filters) })
    return data
  },

  async unreadSummary(): Promise<CollectionUnreadSummary> {
    const { data } = await api.get<CollectionUnreadSummary>(`${BASE}/unread-summary`)
    return data
  },

  /** Not-closed tasks in each of the year's 12 months (independent of page filters). */
  async monthCounts(year: number): Promise<CollectionMonthCount[]> {
    const { data } = await api.get<{ year: number; months: CollectionMonthCount[] }>(`${BASE}/month-counts`, {
      params: { year },
    })
    return data.months
  },

  /**
   * Renders the ledger statement PDF from the document lines edited in the
   * export window. Nothing is saved; the server recomputes the total.
   */
  async statementPdf(taskId: number, items: StatementLine[]): Promise<Blob> {
    try {
      const { data } = await api.post<Blob>(`${BASE}/${taskId}/statement.pdf`, { items }, { responseType: 'blob' })
      return data
    } catch (err) {
      // With responseType 'blob' the error body is a Blob too; restore the JSON
      // so callers read `detail` (and its `code`) like any other error.
      const response = (err as { response?: { data?: unknown } }).response
      if (response?.data instanceof Blob) {
        try { response.data = JSON.parse(await response.data.text()) } catch { /* not JSON */ }
      }
      throw err
    }
  },

  /** The VAT rate in force now ("0.1800"), for form previews only. */
  async vatRate(): Promise<string> {
    const { data } = await api.get<{ vat_rate: string }>(`${BASE}/vat-rate`)
    return data.vat_rate
  },

  async projectOptions(): Promise<CollectionProjectOption[]> {
    const { data } = await api.get<CollectionProjectOption[]>(`${BASE}/project-options`)
    return data
  },

  /** Users pre-selected as assignees in the new-task form (a suggestion, never enforced). */
  async defaultAssignees(): Promise<CollectionUserBrief[]> {
    const { data } = await api.get<CollectionUserBrief[]>(`${BASE}/default-assignees`)
    return data
  },

  async create(input: CollectionTaskCreateInput): Promise<CollectionTaskDetail> {
    const { data } = await api.post<CollectionTaskDetail>(`${BASE}/`, input)
    return data
  },

  async get(taskId: number): Promise<CollectionTaskDetail> {
    const { data } = await api.get<CollectionTaskDetail>(`${BASE}/${taskId}`)
    return data
  },

  async history(taskId: number, page = 1, pageSize = 50): Promise<CollectionAuditPage> {
    const { data } = await api.get<CollectionAuditPage>(`${BASE}/${taskId}/history`, {
      params: { page, page_size: pageSize },
    })
    return data
  },

  async update(taskId: number, input: CollectionTaskUpdateInput): Promise<CollectionTaskDetail> {
    const { data } = await api.patch<CollectionTaskDetail>(`${BASE}/${taskId}`, input)
    return data
  },

  async moveMonth(taskId: number, billingMonth: string, reason?: string): Promise<CollectionTaskDetail> {
    const { data } = await api.post<CollectionTaskDetail>(`${BASE}/${taskId}/move-month`, {
      billing_month: billingMonth,
      reason: reason?.trim() || null,
    })
    return data
  },

  async setStatus(taskId: number, status: CollectionStatus): Promise<CollectionTaskDetail> {
    const { data } = await api.post<CollectionTaskDetail>(`${BASE}/${taskId}/status`, { status })
    return data
  },

  async archive(taskId: number): Promise<CollectionTaskDetail> {
    const { data } = await api.post<CollectionTaskDetail>(`${BASE}/${taskId}/archive`)
    return data
  },

  async unarchive(taskId: number): Promise<CollectionTaskDetail> {
    const { data } = await api.post<CollectionTaskDetail>(`${BASE}/${taskId}/unarchive`)
    return data
  },

  /**
   * `note` is required (the server rejects an empty / whitespace-only one).
   * `vatIncluded` omitted = VAT included; the server freezes the rate.
   */
  async addAdjustment(taskId: number, amount: string, note: string, vatIncluded?: boolean) {
    const { data } = await api.post<{ adjustment: CollectionAdjustment; total_amount: string }>(
      `${BASE}/${taskId}/adjustments`,
      { amount, note: note.trim(), ...(vatIncluded === undefined ? {} : { vat_included: vatIncluded }) }
    )
    return data
  },

  /** Only the VAT choice of an adjustment can change (never its amount or note). */
  async updateAdjustmentVat(taskId: number, adjustmentId: number, vatIncluded: boolean) {
    const { data } = await api.patch<{ adjustment: CollectionAdjustment; total_amount: string }>(
      `${BASE}/${taskId}/adjustments/${adjustmentId}`,
      { vat_included: vatIncluded }
    )
    return data
  },

  /**
   * `single` only: a positive amount; the server keeps the total ≥ 0.
   * `vatIncluded` omitted = keep the current choice (required for an amount saved before VAT support).
   */
  async updateInitialAmount(taskId: number, initialAmount: string, vatIncluded?: boolean) {
    const { data } = await api.patch<{ initial_amount: string; initial_vat: CollectionVatFields; total_amount: string }>(
      `${BASE}/${taskId}/initial-amount`,
      { initial_amount: initialAmount, ...(vatIncluded === undefined ? {} : { initial_vat_included: vatIncluded }) }
    )
    return data
  },

  async addLedgerItem(taskId: number, input: LedgerItemInput) {
    const { data } = await api.post<{ item: CollectionLedgerItem; total_amount: string }>(
      `${BASE}/${taskId}/ledger-items`,
      input
    )
    return data
  },

  async updateLedgerItem(taskId: number, itemId: number, input: Partial<LedgerItemInput>) {
    const { data } = await api.patch<{ item: CollectionLedgerItem; total_amount: string }>(
      `${BASE}/${taskId}/ledger-items/${itemId}`,
      input
    )
    return data
  },

  async archiveLedgerItem(taskId: number, itemId: number) {
    const { data } = await api.post<{ item: CollectionLedgerItem; total_amount: string }>(
      `${BASE}/${taskId}/ledger-items/${itemId}/archive`
    )
    return data
  },

  async uploadAttachment(taskId: number, file: File): Promise<TaskAttachmentType> {
    const formData = new FormData()
    formData.append('file', file)
    const { data } = await api.post<TaskAttachmentType>(`${BASE}/${taskId}/attachments`, formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
    return data
  },

  /**
   * Stores the statement as a new file of the task (named with the export date
   * and time). Called when the user exports, never for the preview.
   */
  async saveStatement(taskId: number, items: StatementLine[]): Promise<TaskAttachmentType> {
    const { data } = await api.post<TaskAttachmentType>(`${BASE}/${taskId}/statement-attachment`, { items })
    return data
  },

  async deleteAttachment(taskId: number, attachmentId: number): Promise<void> {
    await api.delete(`${BASE}/${taskId}/attachments/${attachmentId}`)
  },
}
