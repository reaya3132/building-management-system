import { beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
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
  cycles: vi.fn(), createCycle: vi.fn(), updateCycle: vi.fn(), history: vi.fn(), cycleDocuments: vi.fn(),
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

const documents = { list: vi.fn(), upload: vi.fn(), remove: vi.fn() }

beforeEach(() => {
  vi.clearAllMocks()
  documents.list.mockResolvedValue([])
  reports.cycleDocuments.mockReturnValue(documents)
})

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
    { id: 1, name: 'בניין א', existing: [{ report_id: 50, name: 'מעלית ראשית', state: 'active' }, { report_id: 51, name: 'מעלית משא', state: 'inactive' }] },
    { id: 2, name: 'בניין ב', existing: [] },
    { id: 3, name: 'בניין ג', existing: [{ report_id: 52, name: 'בדיקת מעלית', state: 'archived' }] },
  ],
}]
const plus = (building: string) => screen.getByRole('button', { name: `הוספת דוח: בדיקת מעלית, ${building}` })
const nameField = (n: number, building: string) => screen.getByRole('textbox', { name: `שם דוח ${n}: בדיקת מעלית, ${building}` })

function renderAdd() {
  reports.options.mockResolvedValue(OPTIONS)
  const onChanged = vi.fn()
  const onClose = vi.fn()
  render(<AddReportsModal isOpen projectId={9} folderId={4} onClose={onClose} onChanged={onChanged} />)
  return { onChanged, onClose, u: userEvent.setup() }
}

describe('AddReportsModal', () => {
  it('offers every building and shows its existing reports as information only', async () => {
    renderAdd()
    expect(await screen.findByText('קיימים 2 דוחות')).toBeInTheDocument()
    expect(screen.getByText('דוח אחד בארכיון')).toBeInTheDocument()
    for (const b of ['בניין א', 'בניין ב', 'בניין ג']) expect(plus(b)).toBeEnabled()
    expect(screen.getByRole('button', { name: 'יצירת דוח' })).toBeDisabled()
  })

  it('creates several named reports of one type for one building', async () => {
    reports.create.mockResolvedValue([])
    const { u, onChanged, onClose } = renderAdd()
    await screen.findByText('בניין ב')
    await u.click(plus('בניין ב'))
    await u.click(plus('בניין ב'))
    await u.clear(nameField(1, 'בניין ב'))
    await u.type(nameField(1, 'בניין ב'), 'מעלית צפונית')
    await u.clear(nameField(2, 'בניין ב'))
    await u.click(plus('בניין א'))
    await u.click(screen.getByRole('button', { name: 'יצירת 3 דוחות' }))
    expect(reports.create).toHaveBeenCalledWith(9, 4, [
      { report_type_item_id: 7, building_id: 1, name: 'בדיקת מעלית' },
      { report_type_item_id: 7, building_id: 2, name: 'מעלית צפונית' },
      { report_type_item_id: 7, building_id: 2, name: null },   // empty = the server uses the type's name
    ])
    await waitFor(() => expect(onClose).toHaveBeenCalled())
    expect(onChanged).toHaveBeenCalled()
  })

  it('clicking a name places the cursor without selecting the text', async () => {
    const { u } = renderAdd()
    await screen.findByText('בניין ב')
    await u.click(plus('בניין ב'))
    const field = nameField(1, 'בניין ב') as HTMLInputElement
    await u.click(field)
    expect(field).toHaveFocus()
    expect(field.selectionStart).toBe(field.selectionEnd)
    await u.keyboard(' צפונית')
    expect(field).toHaveValue('בדיקת מעלית צפונית')
  })

  it('only suggests another name when two reports share one, and never blocks', async () => {
    const { u } = renderAdd()
    await screen.findByText('בניין ב')
    await u.click(plus('בניין ג'))
    expect(screen.queryByText(/יש כמה דוחות באותו שם/)).toBeNull()   // the same name is only in the archive
    await u.click(plus('בניין ב'))
    await u.click(plus('בניין ב'))
    expect(screen.getByText(/יש כמה דוחות באותו שם/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'יצירת 3 דוחות' })).toBeEnabled()
    await u.type(nameField(2, 'בניין ב'), ' 2')
    expect(screen.queryByText(/יש כמה דוחות באותו שם/)).toBeNull()
    await u.click(screen.getByRole('button', { name: 'הפחתת דוח: בדיקת מעלית, בניין ב' }))
    expect(screen.getByRole('button', { name: 'יצירת 2 דוחות' })).toBeInTheDocument()
  })

  it('adds one report to every building, and keeps the choice when creation fails', async () => {
    reports.create.mockRejectedValue({ response: { status: 409, data: { detail: { code: 'folder_archived' } } } })
    const { u, onClose } = renderAdd()
    await u.click(await screen.findByRole('button', { name: 'דוח לכל בניין' }))
    await u.click(screen.getByRole('button', { name: 'יצירת 3 דוחות' }))
    expect(await screen.findByText(/התיקייה בארכיון/)).toBeInTheDocument()
    expect(onClose).not.toHaveBeenCalled()
    expect(nameField(1, 'בניין א')).toHaveValue('בדיקת מעלית')
  })
})

// ── the report page ───────────────────────────────────────────────────────────

function report(overrides: Partial<PeriodicReport> = {}): PeriodicReport {
  return {
    id: 11, project_id: 9, folder_id: 4, name: 'בדיקת מעלית', description: null, details: null,
    report_type: { id: 7, name: 'בדיקת מעלית', is_archived: false }, building: { id: 2, name: 'בניין ב' },
    lifecycle_state: 'preparation', periodicity: null, reminder_days: null, primary_assignee: null, assignees: [],
    current_cycle: null, missing_document: false, past_cycles_missing_documents: 0, validity_color: null, is_archived: false, archived_at: null, archived_by: null, archive_source: null,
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
      supplier_id: null, primary_assignee: null, assignees: [], is_current: true, document_count: 0, missing_document: false, created_at: '2026-01-01T00:00:00Z', created_by: null }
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
  const base = { periodicity: { value: 1, unit: 'month' as const }, supplier_id: null, assignees: [], document_count: 0, missing_document: false, created_by: null }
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

  it('shows the documents of the current cycle, and says when one is missing', async () => {
    renderPage({ ...active, missing_document: true }, true, [current, previous])
    await waitFor(() => expect(screen.getAllByText('חסר מסמך')).toHaveLength(2))   // beside the state and in the section
    expect(reports.cycleDocuments).toHaveBeenLastCalledWith(9, 11, 2)
    expect(screen.getByRole('button', { name: 'העלאת מסמכים' })).toBeInTheDocument()
  })

  it('a past cycle has its own documents, and a viewer only looks', async () => {
    renderPage({ ...active, missing_document: true }, false, [current, previous], 1)
    expect(await screen.findByRole('region', { name: 'מסמכים' })).toBeInTheDocument()
    expect(reports.cycleDocuments).toHaveBeenLastCalledWith(9, 11, 1)
    expect(screen.queryByText('חסר מסמך')).toBeNull()               // this cycle is not the one missing it
    expect(screen.queryByRole('button', { name: 'העלאת מסמכים' })).toBeNull()
  })

  it('marks past cycles without a document: beside the clock, in the list and on the cycle page', async () => {
    const past = { ...previous, missing_document: true }
    const r = { ...active, past_cycles_missing_documents: 1 }
    renderPage(r, true, [current, past])
    expect(await screen.findByRole('img', { name: 'במחזור קודם אחד חסר מסמך' })).toBeInTheDocument()
    expect(screen.queryByText('חסר מסמך')).toBeNull()               // the current cycle is fine
    cleanup()
    renderPage(r, true, [current, past], 'all')
    const row = await screen.findByRole('row', { name: /1\. בדיקת מעלית/ })
    expect(within(row).getByRole('img', { name: 'חסר מסמך' })).toBeInTheDocument()
    expect(screen.getAllByRole('img', { name: 'חסר מסמך' })).toHaveLength(1)
    cleanup()
    renderPage(r, true, [current, past], 1)
    await waitFor(() => expect(screen.getAllByText('חסר מסמך')).toHaveLength(2))
  })

  it('edits the dates of the current cycle together with the details', async () => {
    renderPage(active, true, [current, previous])
    const u = userEvent.setup()
    await u.click(await screen.findByRole('button', { name: 'עריכה' }))
    const end = screen.getByLabelText(/תאריך סיום/)
    expect(screen.getByLabelText(/תאריך התחלה/)).toHaveValue('2026-02-01')
    const save = screen.getByRole('button', { name: 'שמירת שינויים' })
    fireEvent.change(end, { target: { value: '2026-01-15' } })
    expect(screen.getByRole('alert')).toHaveTextContent('לפני תאריך ההתחלה')
    expect(save).toBeDisabled()
    fireEvent.change(end, { target: { value: '2026-03-20' } })
    reports.updateCycle.mockResolvedValue({})
    await u.click(save)
    expect(reports.updateCycle).toHaveBeenCalledWith(9, 11, 2, { end_date: '2026-03-20' })
    expect(reports.update).not.toHaveBeenCalled()                  // nothing of the report itself changed
    await waitFor(() => expect(screen.queryByLabelText(/תאריך סיום/)).toBeNull())
  })

  it('when the details are refused after the dates were saved, a retry sends only the details', async () => {
    renderPage(active, true, [current, previous])
    const u = userEvent.setup()
    await u.click(await screen.findByRole('button', { name: 'עריכה' }))
    fireEvent.change(screen.getByLabelText(/תאריך התחלה/), { target: { value: '2026-02-02' } })
    await u.type(screen.getByRole('textbox', { name: /שם/ }), ' א')
    reports.updateCycle.mockResolvedValue({})
    reports.update.mockRejectedValueOnce({ response: { data: { detail: { code: 'name_too_long' } } } })
    await u.click(screen.getByRole('button', { name: 'שמירת שינויים' }))
    expect(await screen.findByText('השם ארוך מדי.')).toBeInTheDocument()
    expect(screen.getByLabelText(/תאריך התחלה/)).toHaveValue('2026-02-02')
    reports.update.mockResolvedValue(active)
    await u.click(screen.getByRole('button', { name: 'שמירת שינויים' }))
    await waitFor(() => expect(reports.update).toHaveBeenCalledTimes(2))
    expect(reports.updateCycle).toHaveBeenCalledTimes(1)
  })

  it('a cycle without an end date keeps it closed, and preparation has no dates yet', async () => {
    renderPage({ ...active, tracking_stopped_at: '2026-02-10T08:00:00Z', current_cycle: { ...current, end_date: null } })
    const u = userEvent.setup()
    await u.click(await screen.findByRole('button', { name: 'עריכה' }))
    expect(screen.getByLabelText(/תאריך סיום/)).toBeDisabled()
    expect(screen.getByText(/נקבע דרך חידוש מעקב/)).toBeInTheDocument()
    cleanup()
    renderPage(report())
    await u.click(await screen.findByRole('button', { name: 'עריכה' }))
    expect(screen.getByText(/ייקבעו בהשלמת ההגדרה/)).toBeInTheDocument()
    expect(screen.queryByLabelText(/תאריך סיום/)).toBeNull()
  })

  it('a report in preparation has no documents section', async () => {
    renderPage(report())
    await screen.findByRole('heading', { level: 1 })
    expect(screen.queryByRole('region', { name: 'מסמכים' })).toBeNull()
  })

  it('an upload refreshes the counts of the report', async () => {
    renderPage({ ...active, missing_document: true }, true, [current, previous])
    const u = userEvent.setup()
    await screen.findByRole('button', { name: 'העלאת מסמכים' })
    reports.get.mockResolvedValue({ ...active, missing_document: false })
    documents.upload.mockResolvedValue([])
    documents.list.mockResolvedValue([{ id: 1, file_name: 'אישור.pdf', preview_url: '/p', download_url: '/d', uploaded_at: '2026-02-01T08:00:00Z', uploaded_by: null }])
    await u.upload(screen.getByLabelText('בחירת קבצים: מסמכים'), new File(['x'], 'אישור.pdf', { type: 'application/pdf' }))
    expect(await screen.findByRole('button', { name: 'אישור.pdf' })).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByText('חסר מסמך')).toBeNull())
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
    expect(within(message).getByRole('button', { name: 'צירוף מסמך' })).toBeInTheDocument()
    await waitFor(() => expect(message).toHaveFocus())
    expect(screen.getByRole('button', { name: '3 מחזורים של בדיקת מעלית' })).toBeInTheDocument()
  })
})
