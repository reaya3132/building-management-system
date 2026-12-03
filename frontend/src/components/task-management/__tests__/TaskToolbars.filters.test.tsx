/**
 * Task screen toolbars: filters live in a panel that stays open while they are
 * combined, every active filter gets its own removable chip, and all the earlier
 * options are still reachable.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Provider } from 'react-redux'
import { MemoryRouter } from 'react-router-dom'
import { configureStore } from '@reduxjs/toolkit'

import TaskBoard from '../TaskBoard'
import TaskList from '../TaskList'
import ArchivedTasksList from '../ArchivedTasksList'
import TaskCalendar from '../../../pages/TaskCalendar'
import authSlice from '../../../store/slices/authSlice'
import permissionsSlice from '../../../store/slices/permissionsSlice'
import api, { getArchivedTasks } from '../../../lib/api'

vi.mock('../../../lib/api', () => {
  const get = vi.fn((url: string) => {
    if (url === '/users/for-tasks') {
      return Promise.resolve({ data: [{ id: 1, full_name: 'Admin' }, { id: 2, full_name: 'Dana' }] })
    }
    if (url === '/outlook/status') return Promise.resolve({ data: { configured: true, connected: false } })
    return Promise.resolve({ data: [] })
  })
  const api = { get, post: vi.fn(), put: vi.fn(), patch: vi.fn(() => Promise.resolve({})), delete: vi.fn(), defaults: {} }
  return {
    default: api,
    avatarUrl: () => null,
    fileAttachmentUrl: () => null,
    getBacklogTasks: vi.fn(() => Promise.resolve([])),
    getArchivedTasks: vi.fn(() => Promise.resolve([])),
    restoreTask: vi.fn(),
  }
})

const renderScreen = (node: React.ReactElement) =>
  render(
    <Provider
      store={configureStore({
        reducer: { auth: authSlice, permissions: permissionsSlice },
        preloadedState: { auth: { me: { id: 1, role: 'Admin', full_name: 'Admin' } } as any },
      })}
    >
      <MemoryRouter>{node}</MemoryRouter>
    </Provider>,
  )

const lastTaskParams = () =>
  vi.mocked(api.get).mock.calls.filter(([url]) => url === '/tasks/').slice(-1)[0]?.[1]?.params

const openPanel = async (name: RegExp) => {
  await userEvent.click(await screen.findByRole('button', { name }))
  return screen.getByRole('dialog')
}

const chips = () => screen.queryByRole('list', { name: 'מסננים פעילים' })
const removeChip = (label: string) => userEvent.click(screen.getByRole('button', { name: `הסר סינון: ${label}` }))

beforeEach(() => {
  vi.clearAllMocks()
  sessionStorage.clear()
})

describe('board toolbar', () => {
  it('combines filters in an open panel and removes them one by one', async () => {
    renderScreen(<TaskBoard />)
    const panel = await openPanel(/^סינון/)
    await within(panel).findByRole('option', { name: 'Dana' })

    await userEvent.selectOptions(within(panel).getByLabelText('משתמש'), '2')
    await userEvent.click(within(panel).getByLabelText('כלול משימות בארכיון'))

    expect(screen.getByRole('dialog')).toBeTruthy()
    await waitFor(() => expect(lastTaskParams()).toEqual({ assigned_to_user_id: 2, include_archived: true }))

    await removeChip('משתמש: Dana')
    await waitFor(() => expect(lastTaskParams()).toEqual({ include_archived: true }))
    await removeChip('כולל ארכיון')
    await waitFor(() => expect(lastTaskParams()).toEqual({}))
    expect(chips()).toBeNull()
  })

  it('switches column grouping from the same panel, without counting it as a filter', async () => {
    renderScreen(<TaskBoard />)
    expect(await screen.findByRole('heading', { name: 'טופלה' })).toBeTruthy()
    const panel = await openPanel(/^סינון/)
    await userEvent.click(within(panel).getByRole('button', { name: 'תוויות' }))
    expect(await screen.findByRole('heading', { name: 'ללא תווית' })).toBeTruthy()
    expect(chips()).toBeNull()
    expect(screen.getByRole('button', { name: 'משימות להיום' })).toBeTruthy()
  })

  it('closes the panel on Escape and keeps the filter chip', async () => {
    renderScreen(<TaskBoard />)
    const panel = await openPanel(/^סינון/)
    await userEvent.click(within(panel).getByLabelText('כלול משימות בארכיון'))
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(chips()).toBeTruthy()
  })
})

describe('list toolbar', () => {
  it('shows chips for user and status, and clears all together', async () => {
    renderScreen(<TaskList />)
    const panel = await openPanel(/^סינון/)
    await within(panel).findByRole('option', { name: 'Dana' })

    await userEvent.selectOptions(within(panel).getByLabelText('משתמש'), '2')
    await userEvent.selectOptions(within(panel).getByLabelText('סטטוס'), 'in_progress')
    expect(screen.getByRole('button', { name: 'הסר סינון: סטטוס: בטיפול' })).toBeTruthy()

    await userEvent.click(within(panel).getByRole('button', { name: 'נקה את כל המסננים' }))
    expect(chips()).toBeNull()
    await waitFor(() => expect(lastTaskParams()).toEqual({}))
    expect(screen.getByPlaceholderText('חיפוש משימה...')).toBeTruthy()
  })
})

describe('archive toolbar', () => {
  const lastArchiveParams = () => vi.mocked(getArchivedTasks).mock.calls.slice(-1)[0]?.[0]

  it('shows the default period as a chip that can be removed', async () => {
    renderScreen(<ArchivedTasksList />)
    await waitFor(() => expect(lastArchiveParams()).toEqual({ preset: 'last_month' }))
    await removeChip('תקופה: חודש אחרון')
    await waitFor(() => expect(lastArchiveParams()).toEqual({}))
  })

  it('clears a full date range and the user at once', async () => {
    renderScreen(<ArchivedTasksList />)
    const panel = await openPanel(/^סינון/)
    await within(panel).findByRole('option', { name: 'Dana' })

    await userEvent.type(within(panel).getByLabelText('מתאריך'), '2026-01-01')
    await userEvent.type(within(panel).getByLabelText('עד תאריך'), '2026-02-01')
    await userEvent.selectOptions(within(panel).getByLabelText('משתמש'), '2')
    expect(within(chips()!).getAllByRole('listitem')).toHaveLength(3)

    await userEvent.click(within(panel).getByRole('button', { name: 'נקה את כל המסננים' }))
    expect(chips()).toBeNull()
    await waitFor(() => expect(lastArchiveParams()).toEqual({}))
  })
})

describe('calendar toolbar', () => {
  it('keeps every option: search, user, archive, display settings and Outlook', async () => {
    renderScreen(<TaskCalendar embedded />)
    expect(await screen.findByPlaceholderText('חיפוש משימות...')).toBeTruthy()
    expect(await screen.findByRole('button', { name: 'סנכרון ל-Outlook' })).toBeTruthy()

    // An admin starts on their own tasks, now visible as a removable chip.
    await removeChip('משתמש: Admin')
    await waitFor(() => expect(lastTaskParams()).not.toHaveProperty('assigned_to_user_id'))

    const filters = await openPanel(/^סינון/)
    await userEvent.click(within(filters).getByLabelText('כלול משימות בארכיון'))
    await waitFor(() => expect(lastTaskParams()).toHaveProperty('include_archived', true))

    const display = within(filters).getByRole('region', { name: 'תצוגה' })
    for (const name of ['לועזי', 'עברי', 'עברי ולועזי']) {
      expect(within(display).getByRole('button', { name })).toBeTruthy()
    }
    expect(within(display).getByLabelText('חגים אסלאמיים')).toBeTruthy()
    expect(within(display).getByLabelText('צבע לDana')).toBeTruthy()
    await userEvent.click(within(display).getByLabelText('חגי ישראל'))
    expect(api.patch).toHaveBeenCalledWith('/users/me', { show_jewish_holidays: false })
  })
})
