/**
 * TaskBoard "today" toggle: the board opens pressed, keeping only tasks that
 * occur today (recurring and multi-day included), without overdue
 * tasks from earlier days; pressing it shows all tasks.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Provider } from 'react-redux'
import { configureStore } from '@reduxjs/toolkit'

import TaskBoard from '../TaskBoard'
import authSlice from '../../../store/slices/authSlice'
import permissionsSlice from '../../../store/slices/permissionsSlice'

let currentTasks: any[] = []

vi.mock('../../../lib/api', () => {
  const get = vi.fn((url: string) => {
    if (url === '/tasks/') return Promise.resolve({ data: currentTasks })
    return Promise.resolve({ data: [] })
  })
  const api = { get, post: vi.fn(), put: vi.fn(), patch: vi.fn(), delete: vi.fn() }
  return {
    default: api,
    avatarUrl: () => null,
    fileAttachmentUrl: () => null,
  }
})

// "Now" is Wednesday 2026-06-10, noon (local time, like the stored task times).
const NOW = new Date(2026, 5, 10, 12, 0, 0)

let nextId = 1
const task = (title: string, start: string | null, end: string | null, extra: object = {}) => ({
  id: nextId++,
  title,
  start_time: start,
  end_time: end,
  status: 'pending',
  assigned_to_user_id: 1,
  labels: [],
  participants: [],
  recurrence_rule: '',
  recurrence_interval: 1,
  ...extra,
})

const TODAY_TASKS = [
  task('פגישה שעברה הבוקר', '2026-06-10T08:00:00', '2026-06-10T09:00:00'),
  task('כל היום', '2026-06-10T00:00:00', '2026-06-10T23:59:59'),
  task('נמשכת כמה ימים', '2026-06-08T00:00:00', '2026-06-12T23:59:59'),
  task('מחזורית שבועית', '2026-05-06T15:00:00', '2026-05-06T16:00:00', { recurrence_rule: 'weekly' }),
  task('טופלה היום', '2026-06-10T10:00:00', '2026-06-10T11:00:00', { status: 'completed' }),
]

const OTHER_TASKS = [
  task('באיחור מאתמול', '2026-06-09T10:00:00', '2026-06-09T11:00:00'),
  task('מחר', '2026-06-11T00:00:00', '2026-06-11T23:59:59'),
  task('מחזורית ביום אחר', '2026-05-07T15:00:00', '2026-05-07T16:00:00', { recurrence_rule: 'weekly' }),
  task('סדרה שהסתיימה', '2026-05-06T15:00:00', '2026-05-06T16:00:00', {
    recurrence_rule: 'weekly',
    recurrence_end_date: '2026-06-01',
  }),
  task('ללא תאריך', null, null),
]

const renderBoard = () =>
  render(
    <Provider
      store={configureStore({
        reducer: { auth: authSlice, permissions: permissionsSlice },
        preloadedState: { auth: { me: { id: 1, role: 'Admin', full_name: 'Admin' } } as any },
      })}
    >
      <TaskBoard />
    </Provider>,
  )

const toggleToday = async () => userEvent.click(await screen.findByRole('button', { name: 'משימות להיום' }))

describe('TaskBoard today filter', () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(NOW)
    currentTasks = [...TODAY_TASKS, ...OTHER_TASKS]
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('opens pressed, on only the tasks occurring today', async () => {
    renderBoard()
    for (const { title } of TODAY_TASKS) {
      expect(await screen.findByText(title, { selector: 'p.font-medium' })).toBeTruthy()
    }
    for (const { title } of OTHER_TASKS) {
      expect(screen.queryByText(title)).toBeNull()
    }
    expect(screen.getByRole('button', { name: 'משימות להיום' }).getAttribute('aria-pressed')).toBe('true')
  })

  it('shows all tasks when released, and only today again when pressed', async () => {
    renderBoard()
    await toggleToday()
    for (const { title } of currentTasks) {
      expect(await screen.findByText(title, { selector: 'p' })).toBeTruthy()
    }
    expect(screen.getByRole('button', { name: 'משימות להיום' }).getAttribute('aria-pressed')).toBe('false')

    await toggleToday()
    expect(screen.queryByText('באיחור מאתמול')).toBeNull()
  })

  it("shows today's occurrence time on a recurring task", async () => {
    currentTasks = [TODAY_TASKS[3]]
    renderBoard()
    expect(await screen.findByText('15:00–16:00')).toBeTruthy()
  })

  it('says so when there is nothing today', async () => {
    currentTasks = OTHER_TASKS
    renderBoard()
    expect((await screen.findByRole('status')).textContent).toBe('אין משימות להיום')
  })
})
