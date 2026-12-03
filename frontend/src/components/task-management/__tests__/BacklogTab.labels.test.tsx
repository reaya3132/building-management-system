/**
 * Backlog tab labels: each row shows its task's labels, and the list can be
 * narrowed to a single label from the filter panel.
 */
import { describe, it, expect, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Provider } from 'react-redux'
import { configureStore } from '@reduxjs/toolkit'

import BacklogTab from '../BacklogTab'
import authSlice from '../../../store/slices/authSlice'
import permissionsSlice from '../../../store/slices/permissionsSlice'

vi.mock('../../../lib/api', () => {
  const LABELS = [
    { id: 1, name: 'דחוף', color: '#EF4444' },
    { id: 2, name: 'לקוח', color: '#3B82F6' },
    { id: 3, name: 'ריקה', color: '#10B981' },
  ]
  const task = (id: number, title: string, labels: object[]) => ({
    id, title, labels, status: 'pending', start_time: null, end_time: null, assigned_to_user_id: 1,
  })
  const get = vi.fn((url: string) => Promise.resolve({ data: url === '/tasks/labels' ? LABELS : [] }))
  return {
    default: { get, post: vi.fn(), put: vi.fn(), patch: vi.fn(), delete: vi.fn() },
    avatarUrl: () => null,
    fileAttachmentUrl: () => null,
    getBacklogTasks: vi.fn(() => Promise.resolve([
      task(1, 'שתי תוויות', [LABELS[0], LABELS[1]]),
      task(2, 'תווית אחת', [LABELS[1]]),
      task(3, 'בלי תוויות', []),
    ])),
  }
})

const renderTab = () =>
  render(
    <Provider
      store={configureStore({
        reducer: { auth: authSlice, permissions: permissionsSlice },
        preloadedState: { auth: { me: { id: 1, role: 'Admin', full_name: 'Admin' } } as any },
      })}
    >
      <BacklogTab />
    </Provider>,
  )

const row = (title: string) => within(screen.getByText(title).closest('li')!)

describe('BacklogTab labels', () => {
  it("shows each task's labels on its row", async () => {
    renderTab()
    await screen.findByText('שתי תוויות')
    expect(row('שתי תוויות').getByText('דחוף')).toBeTruthy()
    expect(row('שתי תוויות').getByText('לקוח')).toBeTruthy()
    expect(row('בלי תוויות').queryByText('לקוח')).toBeNull()
  })

  it('filters by label and removes the filter from its chip', async () => {
    renderTab()
    await screen.findByText('שתי תוויות')
    await userEvent.click(screen.getByRole('button', { name: /^סינון/ }))
    const select = within(screen.getByRole('dialog')).getByLabelText('תווית')

    await userEvent.selectOptions(select, '1')
    expect(screen.getByText('שתי תוויות')).toBeTruthy()
    expect(screen.queryByText('תווית אחת')).toBeNull()
    expect(screen.queryByText('בלי תוויות')).toBeNull()

    await userEvent.selectOptions(select, '3')
    expect(screen.getByText('אין משימות עם התווית שנבחרה')).toBeTruthy()

    await userEvent.click(screen.getByRole('button', { name: 'הסר סינון: תווית: ריקה' }))
    expect(screen.getByText('בלי תוויות')).toBeTruthy()
  })
})
