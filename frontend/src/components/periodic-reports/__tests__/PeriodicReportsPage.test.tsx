import { beforeEach, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, useLocation } from 'react-router-dom'

const folders = vi.hoisted(() => ({ projects: vi.fn(), list: vi.fn() }))
vi.mock('../../../lib/periodicReportsApi', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../../lib/periodicReportsApi')>()),
  reportFoldersApi: folders,
  useReportsAccess: () => ({ canEnter: true, canView: () => true, canManage: () => false }),
}))
vi.mock('../FolderReports', () => ({
  default: ({ folderId, onOpenReport }: { folderId: number; onOpenReport: (id: number) => void }) =>
    <button type="button" onClick={() => onOpenReport(11)}>folder {folderId}</button>,
}))
vi.mock('../ReportPage', () => ({
  default: ({ projectId, reportId, onClose }: { projectId: number; reportId: number; onClose: () => void }) =>
    <button type="button" onClick={onClose}>report {projectId}/{reportId}</button>,
}))
vi.mock('../ReportsOverview', () => ({ default: () => <div>reports table</div> }))

import PeriodicReports from '../../../pages/PeriodicReports'

const Url = () => <output data-testid="url">{useLocation().search}</output>

beforeEach(() => {
  folders.projects.mockResolvedValue([{ id: 9, name: 'מגדלי העיר', is_active: true }])
  folders.list.mockResolvedValue([{ id: 4, project_id: 9, name: 'בטיחות', folder_type: { id: 1, name: 'בטיחות', is_archived: false },
    buildings: [], is_archived: false, archived_at: null, archived_by: null, created_at: '2026-12-01T08:00:00Z', created_by: null, restored_existing: false }])
})

it('project → folder list → folder → report as a full page, and back to the folder', async () => {
  const u = userEvent.setup()
  render(<MemoryRouter initialEntries={['/periodic-reports?project=9']}><PeriodicReports /><Url /></MemoryRouter>)
  // the first render of the whole page can take over a second on a busy machine
  await u.click(await screen.findByRole('button', { name: 'בטיחות' }, { timeout: 4000 }))
  await u.click(screen.getByRole('button', { name: 'folder 4' }))
  const page = screen.getByRole('button', { name: 'report 9/11' })
  expect(screen.queryByRole('heading', { name: /מגדלי העיר/ })).toBeNull()   // nothing behind the report
  await u.click(page)
  expect(screen.getByRole('button', { name: 'folder 4' })).toBeInTheDocument()
  expect(screen.getByTestId('url')).toHaveTextContent('?project=9&mfolder=4')
})

it('a project can also show all its reports in one table', async () => {
  const u = userEvent.setup()
  render(<MemoryRouter initialEntries={['/periodic-reports?project=9']}><PeriodicReports /></MemoryRouter>)
  await u.click(await screen.findByRole('button', { name: 'כל דוחות הפרויקט' }))
  expect(screen.getByText('reports table')).toBeInTheDocument()
})
