import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Provider } from 'react-redux'
import { MemoryRouter } from 'react-router-dom'
import { configureStore } from '@reduxjs/toolkit'
import authReducer from '../../../store/slices/authSlice'
import permissionsReducer from '../../../store/slices/permissionsSlice'
import notificationsReducer from '../../../store/slices/notificationsSlice'
import type { PeriodicReport, ReportTypeOption } from '../../../lib/periodicReportsApi'

const reports = vi.hoisted(() => ({
  options: vi.fn(), list: vi.fn(), create: vi.fn(), get: vi.fn(), update: vi.fn(), remove: vi.fn(),
  completeSetup: vi.fn(), archive: vi.fn(), restore: vi.fn(), stopTracking: vi.fn(), resumeTracking: vi.fn(),
  cycles: vi.fn(), createCycle: vi.fn(), updateCycle: vi.fn(), history: vi.fn(),
}))

vi.mock('../../../lib/periodicReportsApi', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../../lib/periodicReportsApi')>()),
  periodicReportsApi: reports,
}))
vi.mock('../../../lib/api', () => ({
  default: { get: vi.fn().mockResolvedValue({ data: { total_unread: 0, count: 0 } }) },
  avatarUrl: (p: string | null) => p,
}))
vi.mock('../../../contexts/ThemeContext', () => ({ useTheme: () => ({ theme: 'light', toggleTheme: vi.fn() }) }))
vi.mock('../../../contexts/InventorySettingsContext', () => ({ useInventorySettings: () => ({ open: vi.fn() }) }))

import AddReportsModal from '../AddReportsModal'
import ReportPage from '../ReportPage'
import { Sidebar } from '../../ui/Sidebar'

beforeEach(() => vi.clearAllMocks())

// ── the menu item ──────────────────────────────────────────────────────────────

function renderSidebar(permissions: { resource_type: string; action: string }[], projectRoles: { project_id: number; role: string }[] = []) {
  const store = configureStore({
    reducer: { auth: authReducer, permissions: permissionsReducer, notifications: notificationsReducer },
    preloadedState: {
      auth: { me: { id: 5, role: 'Member', full_name: 'בודק' } } as any,
      permissions: { permissions: permissions.map((p) => ({ ...p, source: 'resource_policy' })), projectRoles, loading: false, loaded: true, error: null },
    } as any,
  })
  render(<Provider store={store}><MemoryRouter><Sidebar isCollapsed={false} onToggle={() => {}} /></MemoryRouter></Provider>)
}

const reportsLink = () => screen.queryByRole('link', { name: /^דוחות/ })

describe('reports menu item', () => {
  it('shows for the report_folder permission', () => {
    renderSidebar([{ resource_type: 'report_folder', action: 'read' }])
    expect(reportsLink()).toHaveAttribute('href', '/periodic-reports')
  })

  it('shows for a project manager without a grant', () => {
    renderSidebar([], [{ project_id: 3, role: 'ProjectManager' }])
    expect(reportsLink()).toHaveAttribute('href', '/periodic-reports')
  })

  it('is hidden otherwise, and the financial item keeps its own name', () => {
    renderSidebar([{ resource_type: 'report', action: 'read' }], [{ project_id: 3, role: 'ProjectViewer' }])
    expect(reportsLink()).toBeNull()
    expect(screen.getByRole('link', { name: /ייצוא נתונים/ })).toHaveAttribute('href', '/reports')
  })
})

// ── adding reports ─────────────────────────────────────────────────────────────

const OPTIONS: ReportTypeOption[] = [{
  report_type: { id: 7, name: 'בדיקת מעלית', is_archived: false },
  buildings: [
    { id: 1, name: 'בניין א', available: false, existing: { report_id: 50, state: 'active' } },
    { id: 2, name: 'בניין ב', available: true, existing: null },
    { id: 3, name: 'בניין ג', available: false, existing: { report_id: 51, state: 'inactive' } },
    { id: 4, name: 'בניין ד', available: false, existing: { report_id: 52, state: 'archived' } },
  ],
}]

describe('AddReportsModal', () => {
  it('lists every building, disables taken ones with the reason, and offers restore only for archived', async () => {
    reports.options.mockResolvedValue(OPTIONS)
    render(<AddReportsModal isOpen projectId={9} folderId={4} onClose={vi.fn()} onChanged={vi.fn()} />)
    const a = await screen.findByRole('checkbox', { name: /בניין א/ })
    expect(a).toBeDisabled()
    expect(screen.getByRole('checkbox', { name: /בניין ב/ })).toBeEnabled()
    expect(screen.getByRole('checkbox', { name: /בניין ג/ })).toBeDisabled()
    expect(screen.getByText('כבר קיים דוח מסוג זה עבור הכתובת')).toBeInTheDocument()
    expect(screen.getByText('קיים דוח לא פעיל מסוג זה עבור הכתובת')).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: /שחזור הדוח הקיים/ })).toHaveLength(1)
  })

  it('creates the chosen reports in one request', async () => {
    reports.options.mockResolvedValue(OPTIONS)
    reports.create.mockResolvedValue([])
    const onChanged = vi.fn()
    const onClose = vi.fn()
    const u = userEvent.setup()
    render(<AddReportsModal isOpen projectId={9} folderId={4} onClose={onClose} onChanged={onChanged} />)
    await u.click(await screen.findByRole('checkbox', { name: /בניין ב/ }))
    await u.click(screen.getByRole('button', { name: 'יצירת דוח' }))
    expect(reports.create).toHaveBeenCalledWith(9, 4, [{ report_type_item_id: 7, building_ids: [2] }])
    await waitFor(() => expect(onClose).toHaveBeenCalled())
    expect(onChanged).toHaveBeenCalled()
  })

  it('keeps the dialog open on a conflict and names it', async () => {
    reports.options.mockResolvedValueOnce(OPTIONS).mockResolvedValueOnce([{
      ...OPTIONS[0], buildings: OPTIONS[0].buildings.map((b) => b.id === 2
        ? { ...b, available: false, existing: { report_id: 60, state: 'preparation' as const } } : b),
    }])
    reports.create.mockRejectedValue({ response: { status: 409, data: { detail: {
      code: 'report_conflicts', conflicts: [{ report_type_item_id: 7, building_id: 2, existing: { report_id: 60, state: 'preparation' } }],
    } } } })
    const onClose = vi.fn()
    const u = userEvent.setup()
    render(<AddReportsModal isOpen projectId={9} folderId={4} onClose={onClose} onChanged={vi.fn()} />)
    await u.click(await screen.findByRole('checkbox', { name: /בניין ב/ }))
    await u.click(screen.getByRole('button', { name: 'יצירת דוח' }))
    expect(await screen.findByText(/לא נוצר אף דוח/)).toBeInTheDocument()
    expect(screen.getByText(/בדיקת מעלית · בניין ב/)).toBeInTheDocument()
    expect(onClose).not.toHaveBeenCalled()
    await waitFor(() => expect(screen.getByRole('checkbox', { name: /בניין ב/ })).toBeDisabled())
  })
})

// ── the report page ───────────────────────────────────────────────────────────

function report(overrides: Partial<PeriodicReport> = {}): PeriodicReport {
  return {
    id: 11, project_id: 9, folder_id: 4, name: 'בדיקת מעלית', description: null, details: null,
    report_type: { id: 7, name: 'בדיקת מעלית', is_archived: false }, building: { id: 2, name: 'בניין ב' },
    lifecycle_state: 'preparation', periodicity: null, reminder_days: null, primary_assignee: null, assignees: [],
    current_cycle: null, validity_color: null, is_archived: false, archived_at: null, archived_by: null, archive_source: null,
    tracking_stopped_at: null, tracking_stopped_by: null, activated_at: null, activated_by: null, read_only: false,
    created_at: '2026-12-01T08:00:00Z', created_by: null, ...overrides,
  }
}

function renderPage(r: PeriodicReport, canManage = true, cycles = r.current_cycle ? [r.current_cycle] : [],
  cyclesView: 'all' | number | null = null) {
  const onCyclesView = vi.fn()
  reports.get.mockResolvedValue(r)
  reports.cycles.mockResolvedValue(cycles)
  render(<ReportPage projectId={9} reportId={r.id} canManage={canManage} users={[{ id: 5, full_name: 'דנה' } as any]}
    cyclesView={cyclesView} onCyclesView={onCyclesView} onClose={vi.fn()} onOpenProject={vi.fn()} onChanged={vi.fn()} />)
  return onCyclesView
}

const toolbar = () => screen.queryByRole('toolbar', { name: 'פעולות על הדוח' })

describe('ReportPage', () => {
  it('offers Complete Setup and delete for a report in preparation', async () => {
    renderPage(report())
    await screen.findByRole('heading', { level: 1, name: 'בדיקת מעלית' })
    const actions = within(toolbar()!)
    expect(actions.getByRole('button', { name: /השלמת הגדרה/ })).toBeInTheDocument()
    expect(actions.getByRole('button', { name: /מחיקה/ })).toBeInTheDocument()
    expect(actions.queryByRole('button', { name: /חידוש אישור/ })).toBeNull()
  })

  it('offers a new cycle and stop tracking for an active, tracked report', async () => {
    const cycle = { id: 1, cycle_no: 1, start_date: '2026-01-01', end_date: '2026-02-01', periodicity: { value: 1, unit: 'month' as const },
      supplier_id: null, primary_assignee: null, assignees: [], is_current: true, created_at: '2026-01-01T00:00:00Z', created_by: null }
    renderPage(report({ lifecycle_state: 'active', periodicity: { value: 1, unit: 'month' }, current_cycle: cycle, validity_color: 'green' }))
    await screen.findByRole('heading', { level: 1, name: 'בדיקת מעלית' })
    const actions = within(toolbar()!)
    expect(actions.getByRole('button', { name: /חידוש אישור/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'הפסקת מעקב' })).toBeInTheDocument()
    expect(actions.queryByRole('button', { name: /מחיקה/ })).toBeNull()
    expect(screen.getAllByText('בתוקף').length).toBeGreaterThan(0)
  })

  it('is view only when the folder is archived', async () => {
    renderPage(report({ read_only: true, is_archived: true, archive_source: 'folder' }))
    expect(await screen.findByText(/התיקייה בארכיון: הדוח זמין לצפייה בלבד/)).toBeInTheDocument()
    expect(toolbar()).toBeNull()
    expect(screen.queryByRole('textbox')).toBeNull()
    expect(screen.queryByRole('button', { name: 'עריכה' })).toBeNull()
  })

  it('shows no actions to a viewer', async () => {
    renderPage(report(), false)
    await screen.findByRole('heading', { level: 1, name: 'בדיקת מעלית' })
    expect(toolbar()).toBeNull()
    expect(screen.queryByRole('button', { name: 'שמירת שינויים' })).toBeNull()
  })

  it('saves only the changed details', async () => {
    renderPage(report())
    reports.update.mockResolvedValue(report({ name: 'שם חדש' }))
    const u = userEvent.setup()
    const edit = await screen.findByRole('button', { name: 'עריכה' })
    expect(screen.queryByRole('textbox')).toBeNull()   // read only until editing is asked for
    await u.click(edit)
    const name = screen.getByRole('textbox', { name: /שם/ })
    await u.clear(name)
    await u.type(name, 'שם חדש')
    await u.click(screen.getByRole('button', { name: 'שמירת שינויים' }))
    expect(reports.update).toHaveBeenCalledWith(9, 11, { name: 'שם חדש' })
    expect(await screen.findByRole('heading', { level: 1, name: 'שם חדש' })).toBeInTheDocument()
    expect(screen.queryByRole('textbox')).toBeNull()
  })

  it('cancelling an edit drops the changes', async () => {
    renderPage(report())
    const u = userEvent.setup()
    await u.click(await screen.findByRole('button', { name: 'עריכה' }))
    await u.type(screen.getByRole('textbox', { name: /שם/ }), ' זמני')
    await u.click(screen.getByRole('button', { name: 'ביטול' }))
    expect(screen.getByRole('heading', { level: 1, name: 'בדיקת מעלית' })).toBeInTheDocument()
    await u.click(screen.getByRole('button', { name: 'עריכה' }))
    expect(screen.getByRole('textbox', { name: /שם/ })).toHaveValue('בדיקת מעלית')
    expect(reports.update).not.toHaveBeenCalled()
  })
})

describe('the pages of the cycles', () => {
  const base = { periodicity: { value: 1, unit: 'month' as const }, supplier_id: null, assignees: [], created_by: null }
  const current = { ...base, id: 2, cycle_no: 2, start_date: '2026-02-01', end_date: '2026-03-01', primary_assignee: null, is_current: true, created_at: '2026-02-01T00:00:00Z' }
  const previous = { ...base, id: 1, cycle_no: 1, start_date: '2025-02-01', end_date: '2026-02-01', periodicity: { value: 12, unit: 'month' as const },
    primary_assignee: { id: 5, full_name: 'אחראי קודם' }, assignees: [{ id: 6, full_name: 'אחראי נוסף' }], is_current: false, created_at: '2025-02-01T00:00:00Z' }
  const active = report({ lifecycle_state: 'active', periodicity: base.periodicity, current_cycle: current, validity_color: 'red' })

  it('the clock on the report leads to all its cycles, and an expired report says so', async () => {
    const open = renderPage(active, true, [current, previous])
    const u = userEvent.setup()
    await u.click(await screen.findByRole('button', { name: '2 מחזורים של בדיקת מעלית' }))
    expect(open).toHaveBeenCalledWith('all')
    expect(screen.getByText('תוקף הדוח פג')).toBeInTheDocument()
    expect(screen.queryByText('1. בדיקת מעלית')).toBeNull()   // past cycles are only on their own page
    expect(reports.history).not.toHaveBeenCalled()
  })

  it('the cycles page opens a previous cycle', async () => {
    const open = renderPage(active, true, [current, previous], 'all')
    const u = userEvent.setup()
    await u.click(await screen.findByRole('button', { name: '1. בדיקת מעלית' }))
    expect(open).toHaveBeenCalledWith(1)
  })

  it('a previous cycle is a full page with its own details, view only', async () => {
    renderPage(active, true, [current, previous], 1)
    expect(await screen.findByRole('heading', { level: 1, name: '1. בדיקת מעלית' })).toBeInTheDocument()
    expect(screen.getByText('כל 12 חודשים')).toBeInTheDocument()
    expect(screen.getByText('אחראי קודם')).toBeInTheDocument()
    expect(screen.getByText('אחראי נוסף')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'עריכה' })).toBeNull()
  })

  it('the current cycle can be edited from its page', async () => {
    renderPage(active, true, [current, previous], 2)
    expect(await screen.findByRole('button', { name: 'עריכה' })).toBeInTheDocument()
  })

  it('from a past cycle, the report and the list of cycles are one click away', async () => {
    const open = renderPage(active, true, [current, previous], 1)
    const u = userEvent.setup()
    await u.click(await screen.findByRole('button', { name: 'חזרה לדוח' }))
    expect(open).toHaveBeenLastCalledWith(null)
    await u.click(screen.getByRole('button', { name: 'כל המחזורים' }))
    expect(open).toHaveBeenLastCalledWith('all')
  })

  it('renewing the approval says clearly what was opened', async () => {
    renderPage(active, true, [current, previous])
    const next = { ...current, id: 3, cycle_no: 3, start_date: '2026-03-01', end_date: '2026-04-01' }
    const u = userEvent.setup()
    await u.click(await screen.findByRole('button', { name: 'חידוש אישור' }))
    reports.createCycle.mockResolvedValue(next)
    reports.get.mockResolvedValue({ ...active, current_cycle: next, validity_color: 'green' })
    reports.cycles.mockResolvedValue([next, current, previous])
    const buttons = screen.getAllByRole('button', { name: 'חידוש אישור' })
    await u.click(buttons.find((b) => b.closest('form')) ?? buttons[buttons.length - 1])
    const message = await screen.findByRole('status')
    expect(message).toHaveTextContent('האישור חודש')
    expect(message).toHaveTextContent('3. בדיקת מעלית')
    await waitFor(() => expect(message).toHaveFocus())
    expect(screen.getByRole('button', { name: '3 מחזורים של בדיקת מעלית' })).toBeInTheDocument()
  })
})
