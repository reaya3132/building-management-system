import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import ProjectBuildingsPanel from '../ProjectBuildingsPanel'

const permissions: Record<string, boolean> = {}
vi.mock('../../../hooks/usePermission', () => ({
  usePermission: (action: string, resource: string) => permissions[`${action}:${resource}`] ?? false,
}))

vi.mock('../../../lib/projectBuildingsApi', async () => {
  const actual = await vi.importActual<typeof import('../../../lib/projectBuildingsApi')>('../../../lib/projectBuildingsApi')
  const api = { list: vi.fn(), create: vi.fn(), update: vi.fn() }
  return { ...actual, default: api, ProjectBuildingsAPI: api }
})

import ProjectBuildingsAPI from '../../../lib/projectBuildingsApi'

const api = ProjectBuildingsAPI as unknown as {
  list: ReturnType<typeof vi.fn>
  create: ReturnType<typeof vi.fn>
  update: ReturnType<typeof vi.fn>
}

const building = (id: number, name: string, shown: boolean) => ({
  id, name, address: null, compound_name: null, project_id: 44, floors_count: 2, units_per_floor: 2,
  has_common_areas: false, show_in_reception_desk: shown, created_at: '2026-01-01T00:00:00', apartments_count: 4,
})

const httpError = (status: number, detail?: string) => ({ response: { status, data: detail ? { detail } : {} } })

const renderPanel = (projectActive = true) =>
  render(<ProjectBuildingsPanel projectId={44} projectName="פרויקט על" projectActive={projectActive} />)

beforeEach(() => {
  vi.clearAllMocks()
  Object.assign(permissions, { 'read:building': true, 'write:building': true, 'update:building': true })
  api.list.mockResolvedValue([building(7, 'אזור א', true), building(8, 'אזור ב', false)])
})

describe('ProjectBuildingsPanel', () => {
  it('lists every building with its desk status, shown or not', async () => {
    renderPanel()
    expect(await screen.findByText('אזור א')).toBeInTheDocument()
    expect(screen.getByText('אזור ב')).toBeInTheDocument()
    expect(screen.getByText('מוצג בדלפק')).toBeInTheDocument()
    expect(screen.getByText('לא מוצג בדלפק')).toBeInTheDocument()
    expect(api.list).toHaveBeenCalledWith(44)
  })

  it('has no delete action anywhere', async () => {
    renderPanel()
    await screen.findByText('אזור א')
    expect(screen.queryByRole('button', { name: /מחיק/ })).not.toBeInTheDocument()
  })

  it('creates a building hidden at the desk by default, without a project_id', async () => {
    api.create.mockResolvedValue(building(9, 'אזור ג', false))
    renderPanel()
    fireEvent.click(await screen.findByText('בניין חדש'))
    fireEvent.change(screen.getByPlaceholderText('לדוגמה: אזור צפוני, בניין D'), { target: { value: '  אזור ג ' } })
    expect(screen.getByRole('checkbox', { name: 'הצג בדלפק הבניין' })).toHaveAttribute('aria-checked', 'false')
    fireEvent.click(screen.getByText('הקם בניין'))
    await waitFor(() => expect(api.create).toHaveBeenCalled())
    const [projectId, payload] = api.create.mock.calls[0]
    expect(projectId).toBe(44)
    expect(payload).toMatchObject({ name: 'אזור ג', show_in_reception_desk: false })
    expect(payload).not.toHaveProperty('project_id')
  })

  it('shows a 409 duplicate-name error inside the modal and keeps it open', async () => {
    api.create.mockRejectedValue(httpError(409, 'כבר קיים בפרויקט זה בניין או אזור בשם הזה'))
    renderPanel()
    fireEvent.click(await screen.findByText('בניין חדש'))
    fireEvent.change(screen.getByPlaceholderText('לדוגמה: אזור צפוני, בניין D'), { target: { value: 'אזור א' } })
    fireEvent.click(screen.getByText('הקם בניין'))
    expect(await screen.findByText('כבר קיים בפרויקט זה בניין או אזור בשם הזה')).toBeInTheDocument()
    expect(screen.getByText('הקם בניין')).toBeInTheDocument()
  })

  it('falls back to a clear message for a 409 / 404 without detail', async () => {
    api.update.mockRejectedValueOnce(httpError(404))
    renderPanel()
    fireEvent.click(await screen.findByRole('button', { name: 'הסתרה מהדלפק: אזור א' }))
    expect(await screen.findByText('הבניין או הפרויקט לא נמצאו')).toBeInTheDocument()
    // The failed save changed nothing: the tag stays in its original state and the list is not reloaded.
    expect(screen.getByRole('button', { name: 'הסתרה מהדלפק: אזור א' })).toHaveTextContent('מוצג בדלפק')
    expect(api.list).toHaveBeenCalledTimes(1)
  })

  it('edits without floor fields or project, and can change desk visibility', async () => {
    api.update.mockResolvedValue(building(8, 'אזור ב', true))
    renderPanel()
    fireEvent.click(await screen.findByRole('button', { name: 'עריכת הבניין אזור ב' }))
    expect(screen.queryByText('מספר קומות')).not.toBeInTheDocument()
    expect(screen.queryByText('דירות בקומה')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('checkbox', { name: 'הצג בדלפק הבניין' }))
    fireEvent.click(screen.getByText('שמירה'))
    await waitFor(() => expect(api.update).toHaveBeenCalled())
    const [projectId, buildingId, changes] = api.update.mock.calls[0]
    expect([projectId, buildingId]).toEqual([44, 8])
    expect(changes).toMatchObject({ name: 'אזור ב', show_in_reception_desk: true })
    for (const field of ['project_id', 'floors_count', 'units_per_floor']) expect(changes).not.toHaveProperty(field)
  })

  it('toggles desk visibility from the list', async () => {
    api.update.mockResolvedValue(building(7, 'אזור א', false))
    renderPanel()
    fireEvent.click(await screen.findByRole('button', { name: 'הסתרה מהדלפק: אזור א' }))
    await waitFor(() => expect(api.update).toHaveBeenCalledWith(44, 7, { show_in_reception_desk: false }))
  })

  it('archived project: no create button, existing buildings stay editable', async () => {
    renderPanel(false)
    await screen.findByText('אזור א')
    expect(screen.queryByText('בניין חדש')).not.toBeInTheDocument()
    expect(screen.getByText(/הפרויקט בארכיון/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'עריכת הבניין אזור א' })).toBeInTheDocument()
  })

  it('without write/update permission: no create, no edit, toggle disabled', async () => {
    Object.assign(permissions, { 'write:building': false, 'update:building': false })
    renderPanel()
    const row = (await screen.findByText('אזור א')).closest('li') as HTMLElement
    expect(screen.queryByText('בניין חדש')).not.toBeInTheDocument()
    expect(within(row).queryByRole('button', { name: /עריכת/ })).not.toBeInTheDocument()
    expect(within(row).getByRole('button', { name: 'הסתרה מהדלפק: אזור א' })).toBeDisabled()
  })
})
