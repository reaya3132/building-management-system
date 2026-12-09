import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ChecklistItem, ChecklistType } from '../../lib/reportCatalogApi'

const catalog = vi.hoisted(() => ({
  types: vi.fn(), list: vi.fn(), create: vi.fn(), update: vi.fn(), reorder: vi.fn(), archive: vi.fn(), restore: vi.fn(),
}))

vi.mock('../../lib/reportCatalogApi', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../lib/reportCatalogApi')>()),
  reportCatalogApi: catalog,
}))
vi.mock('../../lib/api', () => ({ default: { get: vi.fn().mockResolvedValue({ data: [{ id: 5, full_name: 'דנה' }] }) } }))

import ReportCatalog from '../ReportCatalog'

const TYPES: ChecklistType[] = [
  { key: 'folder_type', label: 'סוג תיקייה', plural_label: 'סוגי תיקיות', links_to: null, module: 'reports', module_label: 'דוחות', module_color: 'blue', can_manage: true, name_locked: true, has_report_defaults: false },
  { key: 'report_type', label: 'סוג דוח', plural_label: 'סוגי דוחות', links_to: 'folder_type', module: 'reports', module_label: 'דוחות', module_color: 'blue', can_manage: true, name_locked: false, has_report_defaults: true },
]

function item(id: number, overrides: Partial<ChecklistItem> = {}): ChecklistItem {
  return {
    id, checklist_type: 'folder_type', name: `פריט ${id}`, description: null, sort_order: id,
    default_primary_assignee: null, default_reminder_days: null, default_assignees: [], linked_items: [],
    is_archived: false, archived_at: null, archived_by: null,
    created_at: '2026-12-01T08:00:00Z', created_by: null, ...overrides,
  }
}

beforeEach(() => {
  vi.clearAllMocks()
  catalog.types.mockResolvedValue(TYPES)
})

describe('ReportCatalog', () => {
  it('builds one tab per type from the server and lists the first type', async () => {
    catalog.list.mockResolvedValue([item(1), item(2)])
    render(<ReportCatalog />)
    expect(await screen.findByText('פריט 1')).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'סוג תיקייה' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByRole('tab', { name: 'סוג דוח' })).toBeInTheDocument()
    expect(screen.getByRole('tablist', { name: 'צ׳קליסטים של דוחות' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /דוחות/, pressed: true })).toBeInTheDocument()
    expect(catalog.list).toHaveBeenCalledWith('folder_type', false)
    expect(screen.queryByText('ימי תזכורת')).not.toBeInTheDocument()
  })

  it('shows report defaults only on the report type tab', async () => {
    catalog.list.mockImplementation(async (type: string) => type === 'report_type'
      ? [item(3, { checklist_type: 'report_type', default_reminder_days: 30,
                   default_primary_assignee: { id: 5, full_name: 'דנה' } })]
      : [])
    const u = userEvent.setup()
    render(<ReportCatalog />)
    await u.click(await screen.findByRole('tab', { name: 'סוג דוח' }))
    expect(await screen.findByText('30 ימים')).toBeInTheDocument()
    expect(screen.getByText('דנה')).toBeInTheDocument()
  })

  it('moves an item down by sending the full new order', async () => {
    catalog.list.mockResolvedValue([item(1), item(2)])
    catalog.reorder.mockResolvedValue(undefined)
    const u = userEvent.setup()
    render(<ReportCatalog />)
    await u.click(await screen.findByRole('button', { name: 'הורדת פריט 1' }))
    await waitFor(() => expect(catalog.reorder).toHaveBeenCalledWith('folder_type', [2, 1]))
  })

  it('locks the name of an existing folder type in the edit form', async () => {
    catalog.list.mockResolvedValue([item(1)])
    const u = userEvent.setup()
    render(<ReportCatalog />)
    await u.click(await screen.findByRole('button', { name: 'עריכת פריט 1' }))
    expect(await screen.findByDisplayValue('פריט 1')).toBeDisabled()
    expect(screen.getByText('לא ניתן לשנות את השם לאחר היצירה.')).toBeInTheDocument()
  })

  it('hides every change for a view-only user', async () => {
    catalog.types.mockResolvedValue(TYPES.map((t) => ({ ...t, can_manage: false })))
    catalog.list.mockResolvedValue([item(1)])
    render(<ReportCatalog />)
    expect(await screen.findByText('פריט 1')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /חדש/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'עריכת פריט 1' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /לארכיון/ })).not.toBeInTheDocument()
  })

  it('shows a friendly empty state with an add button', async () => {
    catalog.list.mockResolvedValue([])
    render(<ReportCatalog />)
    expect(await screen.findByText('עדיין לא הוגדר סוג תיקייה')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'הוספת סוג תיקייה ראשון' })).toBeInTheDocument()
  })

  it('lists archived items under the archive toggle', async () => {
    catalog.list.mockImplementation(async (_t: string, archived: boolean) =>
      archived ? [item(1), item(2, { is_archived: true })] : [item(1)])
    const u = userEvent.setup()
    render(<ReportCatalog />)
    await screen.findByText('פריט 1')
    await u.click(screen.getByRole('button', { name: 'ארכיון' }))
    expect(await screen.findByText('פריט 2')).toBeInTheDocument()
    expect(screen.queryByText('פריט 1')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'שחזור פריט 2' })).toBeInTheDocument()
  })

  it('shows the folder types of each report type as tags', async () => {
    catalog.list.mockImplementation(async (type: string) => type === 'report_type'
      ? [item(3, { checklist_type: 'report_type', linked_items: [
          { id: 1, checklist_type: 'folder_type', name: 'מעליות', is_archived: false },
          { id: 2, checklist_type: 'folder_type', name: 'גז', is_archived: true }] }),
         item(4, { checklist_type: 'report_type' })]
      : [item(1, { name: 'מעליות' }), item(2, { name: 'גז', is_archived: true })])
    const u = userEvent.setup()
    render(<ReportCatalog />)
    await u.click(await screen.findByRole('tab', { name: 'סוג דוח' }))
    expect(await screen.findByRole('columnheader', { name: 'סוגי תיקיות' })).toBeInTheDocument()
    expect(screen.getByText('גז')).toHaveAttribute('title', 'בארכיון')
    expect(screen.getByText('ללא שיוך')).toBeInTheDocument()
    expect(catalog.list).toHaveBeenCalledWith('folder_type', true)  // options for the form
  })

  it('sends only the changed folder types when editing a report type', async () => {
    catalog.list.mockImplementation(async (type: string) => type === 'report_type'
      ? [item(3, { checklist_type: 'report_type', linked_items: [
          { id: 1, checklist_type: 'folder_type', name: 'מעליות', is_archived: false }] })]
      : [item(1, { name: 'מעליות' }), item(2, { name: 'גז' })])
    catalog.update.mockResolvedValue(undefined)
    const u = userEvent.setup()
    render(<ReportCatalog />)
    await u.click(await screen.findByRole('tab', { name: 'סוג דוח' }))
    await u.click(await screen.findByRole('button', { name: 'עריכת פריט 3' }))
    expect(await screen.findByText('סוגי תיקיות (אפשר לבחור כמה)', { exact: false })).toBeInTheDocument()
    await u.click(screen.getByRole('button', { name: 'שמירה' }))
    expect(catalog.update).not.toHaveBeenCalled()  // nothing changed
  })
})
