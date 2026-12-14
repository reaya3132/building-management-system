import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { OverviewPage, OverviewRow, ProjectSummary } from '../../../lib/periodicReportsApi'

const overview = vi.hoisted(() => ({ reports: vi.fn(), projects: vi.fn() }))

vi.mock('../../../lib/periodicReportsApi', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../../lib/periodicReportsApi')>()),
  overviewApi: overview,
}))

import ReportsOverview from '../ReportsOverview'
import ProjectsGrid from '../ProjectsGrid'
import { daysLabel } from '../../../lib/periodicReportsApi'

beforeEach(() => vi.clearAllMocks())

function row(overrides: Partial<OverviewRow> = {}): OverviewRow {
  return {
    id: 1, name: 'בדיקת מעלית', report_type: { id: 7, name: 'בדיקת מעלית' }, project: { id: 9, name: 'מגדלי העיר' },
    building: { id: 2, name: 'בניין א' }, folder: { id: 4, name: 'בטיחות' }, lifecycle_state: 'active',
    tracking_stopped: false, cycle_start_date: '2026-01-01', cycle_end_date: '2026-12-10', bucket: 'expired',
    days_to_end: -3, periodicity_value: 12, periodicity_unit: 'month', cycle_count: 3, missing_document: false, past_cycles_missing_documents: 2, ...overrides,
  }
}

function page(items: OverviewRow[], total = items.length): OverviewPage {
  return {
    items, total, page: 1, page_size: 25,
    counts: { expired: 1, due_soon: 2, valid: 3, preparation: 4, no_end_date: 0 },
    report_types: [{ id: 7, name: 'בדיקת מעלית' }],
    buildings: [{ id: 2, name: 'בניין א' }],
  }
}

describe('ReportsOverview', () => {
  it('shows the bucket counts and the rows with days left', async () => {
    overview.reports.mockResolvedValue(page([row(), row({ id: 2, name: 'גנרטור', bucket: 'due_soon', missing_document: true, past_cycles_missing_documents: 0, days_to_end: 6, cycle_end_date: '2026-12-19' })]))
    render(<ReportsOverview filters={{}} onFiltersChange={vi.fn()} projects={[{ id: 9, name: 'מגדלי העיר' }]} refreshKey={0} onOpenReport={vi.fn()} onOpenCycles={vi.fn()} />)
    expect(await screen.findByText('גנרטור')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /מתוזמנים\s*2/ })).toBeInTheDocument()
    expect(screen.getByText('לפני 3 ימים')).toBeInTheDocument()
    expect(screen.getByText('בעוד 6 ימים')).toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: 'פרויקט · בניין' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /הכל\s*10/ })).toBeInTheDocument()
    expect(screen.getAllByText('כל 12 חודשים')).toHaveLength(2)
    const expired = screen.getByRole('row', { name: /בדיקת מעלית/ })
    expect(expired.className).toMatch(/bg-red-50/)
    expect(within(expired).getByRole('img', { name: 'ב-2 מחזורים קודמים חסר מסמך' })).toBeInTheDocument()
    expect(within(expired).queryByRole('img', { name: 'חסר מסמך' })).toBeNull()
    const generator = screen.getByRole('row', { name: /גנרטור/ })
    expect(within(generator).getByRole('img', { name: 'חסר מסמך' })).toBeInTheDocument()
    expect(within(generator).queryByRole('img', { name: /מחזור/ })).toBeNull()
    expect(screen.queryByRole('columnheader', { name: 'מסמכים' })).toBeNull()
    expect(within(expired).getByText('3')).toBeInTheDocument()   // cycles
    expect(overview.reports).toHaveBeenCalledWith(expect.objectContaining({ sort: 'end_date', page: 1, page_size: 25 }))
  })

  it('filters by a bucket card and sends the filters to the server', async () => {
    overview.reports.mockResolvedValue(page([row()]))
    const onChange = vi.fn()
    const u = userEvent.setup()
    const { rerender } = render(<ReportsOverview filters={{}} onFiltersChange={onChange} refreshKey={0} onOpenReport={vi.fn()} onOpenCycles={vi.fn()} />)
    await u.click(await screen.findByRole('button', { name: /^פג תוקף\s*1/ }))
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ bucket: 'expired', page: undefined }))
    rerender(<ReportsOverview filters={{ bucket: 'expired', type: 7 }} onFiltersChange={onChange} refreshKey={0} onOpenReport={vi.fn()} onOpenCycles={vi.fn()} />)
    await waitFor(() => expect(overview.reports).toHaveBeenLastCalledWith(
      expect.objectContaining({ bucket: 'expired', report_type_item_id: 7 })))
    expect(await screen.findByRole('button', { name: 'הסרת הסינון בדיקת מעלית' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'ניקוי סינון' })).toBeInTheDocument()
  })

  it('inside a project: fixed project, no project column, row opens the report', async () => {
    overview.reports.mockResolvedValue(page([row()]))
    const onOpen = vi.fn()
    const onCycles = vi.fn()
    const u = userEvent.setup()
    render(<ReportsOverview filters={{ project: 3 }} onFiltersChange={vi.fn()} fixedProjectId={9} refreshKey={0} onOpenReport={onOpen} onOpenCycles={onCycles} />)
    await u.click(await screen.findByRole('row', { name: /בדיקת מעלית/ }))
    expect(onOpen).toHaveBeenCalledWith(expect.objectContaining({ id: 1 }))
    await u.click(screen.getByRole('button', { name: '3 מחזורים של בדיקת מעלית' }))
    expect(onCycles).toHaveBeenCalledWith(expect.objectContaining({ id: 1 }))
    expect(onOpen).toHaveBeenCalledTimes(1)   // the clock does not also open the report
    const headers = screen.getAllByRole('columnheader').map((h) => h.textContent?.trim())
    expect(headers.indexOf('תאריך סיום')).toBe(headers.indexOf('תאריך התחלה') + 1)
    expect(screen.getByRole('columnheader', { name: 'בניין' })).toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: 'בניין' })).toBeInTheDocument()
    expect(screen.queryByRole('combobox', { name: 'פרויקט' })).toBeNull()
    expect(overview.reports).toHaveBeenCalledWith(expect.objectContaining({ project_id: 9 }))
  })

  it('shows an empty state with a way to clear filters', async () => {
    overview.reports.mockResolvedValue(page([]))
    const onChange = vi.fn()
    const u = userEvent.setup()
    render(<ReportsOverview filters={{ bucket: 'valid' }} onFiltersChange={onChange} refreshKey={0} onOpenReport={vi.fn()} onOpenCycles={vi.fn()} />)
    expect(await screen.findByText('לא נמצאו דוחות מתאימים')).toBeInTheDocument()
    await u.click(screen.getByRole('button', { name: 'ניקוי הסינון' }))
    expect(onChange).toHaveBeenCalledWith({ folder: undefined, sort: undefined })
  })
})

describe('ProjectsGrid', () => {
  it('lists project cards with counts and opens a project', async () => {
    const p: ProjectSummary = { id: 9, name: 'מגדלי העיר', is_active: true, folder_count: 3, report_count: 5,
      counts: { expired: 2, due_soon: 0, valid: 3, preparation: 0, no_end_date: 0 } }
    overview.projects.mockResolvedValue([p])
    const onOpen = vi.fn()
    const u = userEvent.setup()
    render(<ProjectsGrid onOpen={onOpen} />)
    expect(await screen.findByText('3 תיקיות · 5 דוחות')).toBeInTheDocument()
    expect(screen.getByText('2 פג תוקף')).toBeInTheDocument()
    await u.click(screen.getByRole('button', { name: /מגדלי העיר/ }))
    expect(onOpen).toHaveBeenCalledWith(p)
  })
})

describe('daysLabel', () => {
  it('reads days left and overdue in Hebrew', () => {
    expect(daysLabel(0)).toBe('היום')
    expect(daysLabel(1)).toBe('בעוד יום אחד')
    expect(daysLabel(-4)).toBe('לפני 4 ימים')
    expect(daysLabel(null)).toBe('')
  })
})
