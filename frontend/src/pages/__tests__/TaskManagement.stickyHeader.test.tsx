/**
 * Task management header: the title, the tabs and the active tab's toolbar sit in
 * one sticky block, and Outlook controls close the calendar's toolbar row.
 */
import { describe, it, expect, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Provider } from 'react-redux'
import { MemoryRouter } from 'react-router-dom'
import { configureStore } from '@reduxjs/toolkit'

import TaskManagement from '../TaskManagement'
import authSlice from '../../store/slices/authSlice'
import permissionsSlice from '../../store/slices/permissionsSlice'

vi.mock('../../lib/api', () => {
  const get = vi.fn((url: string) => {
    if (url === '/outlook/status') return Promise.resolve({ data: { configured: true, connected: false } })
    return Promise.resolve({ data: [] })
  })
  const api = { get, post: vi.fn(), put: vi.fn(), patch: vi.fn(), delete: vi.fn(), defaults: {} }
  return {
    default: api,
    avatarUrl: () => null,
    fileAttachmentUrl: () => null,
    getSuperTasks: vi.fn(() => Promise.resolve([])),
    getBacklogTasks: vi.fn(() => Promise.resolve([])),
    getArchivedTasks: vi.fn(() => Promise.resolve([])),
    restoreTask: vi.fn(),
  }
})

const renderPage = (tab: string) =>
  render(
    <Provider
      store={configureStore({
        reducer: { auth: authSlice, permissions: permissionsSlice },
        preloadedState: { auth: { me: { id: 1, role: 'Admin', full_name: 'Admin' } } as any },
      })}
    >
      <MemoryRouter initialEntries={[`/task-management?tab=${tab}`]}>
        <TaskManagement />
      </MemoryRouter>
    </Provider>,
  )

const stickyHeader = () => screen.getByRole('heading', { name: 'ניהול משימות' }).closest('.sticky') as HTMLElement

describe('task management sticky header', () => {
  it('holds the title, the tabs and the toolbar of the active tab', async () => {
    renderPage('board')
    const today = await screen.findByRole('button', { name: 'משימות להיום' })
    expect(stickyHeader().contains(screen.getByRole('navigation', { name: 'תצוגות ניהול משימות' }))).toBe(true)
    expect(stickyHeader().contains(today)).toBe(true)

    await userEvent.click(screen.getByRole('button', { name: 'משימות' }))
    const search = await screen.findByPlaceholderText('חיפוש משימה...')
    expect(stickyHeader().contains(search)).toBe(true)
    await waitFor(() => expect(screen.queryByRole('button', { name: 'משימות להיום' })).toBeNull())
  })

  it('places the Outlook controls at the far end of the calendar toolbar', async () => {
    renderPage('calendar')
    const outlook = await screen.findByRole('button', { name: 'סנכרון ל-Outlook' })
    expect(stickyHeader().contains(outlook)).toBe(true)
    expect(outlook.parentElement?.className).toContain('ms-auto')
    expect(outlook.parentElement?.nextElementSibling).toBeNull()
  })
})
