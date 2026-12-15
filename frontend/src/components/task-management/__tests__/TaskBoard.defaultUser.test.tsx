/**
 * TaskBoard user filter: like the calendar, an Admin opens on their own tasks
 * and can widen to everyone; other users are not filtered by the board.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Provider } from 'react-redux'
import { configureStore } from '@reduxjs/toolkit'

import TaskBoard from '../TaskBoard'
import api from '../../../lib/api'
import authSlice from '../../../store/slices/authSlice'
import permissionsSlice from '../../../store/slices/permissionsSlice'

vi.mock('../../../lib/api', () => {
  const get = vi.fn((url: string) =>
    Promise.resolve({ data: url === '/users/for-tasks' ? [{ id: 1, full_name: 'מנהלת' }, { id: 2, full_name: 'עובד' }] : [] }),
  )
  return { default: { get, post: vi.fn(), put: vi.fn(), patch: vi.fn(), delete: vi.fn() }, avatarUrl: () => null, fileAttachmentUrl: () => null }
})

const renderBoard = (role: string) =>
  render(
    <Provider
      store={configureStore({
        reducer: { auth: authSlice, permissions: permissionsSlice },
        preloadedState: { auth: { me: { id: 1, role, full_name: 'מנהלת' } } as any },
      })}
    >
      <TaskBoard />
    </Provider>,
  )

const lastTasksParams = () =>
  vi.mocked(api.get).mock.calls.filter(([url]) => url === '/tasks/').slice(-1)[0]?.[1]?.params

describe('TaskBoard default user filter', () => {
  beforeEach(() => vi.clearAllMocks())

  it('starts an Admin on their own tasks, shown as a removable chip', async () => {
    renderBoard('Admin')
    const remove = await screen.findByRole('button', { name: 'הסר סינון: משתמש: מנהלת' })
    expect(lastTasksParams()).toMatchObject({ assigned_to_user_id: 1 })

    await userEvent.click(remove)
    await waitFor(() => expect(lastTasksParams()?.assigned_to_user_id).toBeUndefined())
    expect(screen.queryByRole('list', { name: 'מסננים פעילים' })).toBeNull()
  })

  it('does not filter a non-Admin', async () => {
    renderBoard('Member')
    await waitFor(() => expect(lastTasksParams()).toBeDefined())
    expect(lastTasksParams()?.assigned_to_user_id).toBeUndefined()
    expect(screen.queryByRole('list', { name: 'מסננים פעילים' })).toBeNull()
  })
})
