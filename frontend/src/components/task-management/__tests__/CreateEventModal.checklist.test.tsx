/**
 * CreateEventModal (board / list / linked tasks "new task") — the shared
 * TaskChecklist in draft mode; items go out in `checklist_items`.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Provider } from 'react-redux'
import { configureStore } from '@reduxjs/toolkit'

import CreateEventModal from '../CreateEventModal'
import authSlice from '../../../store/slices/authSlice'

vi.mock('../../../lib/api', () => {
  const get = vi.fn((url: string) => Promise.resolve({ data: url.includes('/users/for-tasks') ? [{ id: 1, full_name: 'דנה' }] : [] }))
  const post = vi.fn(() => Promise.resolve({ data: { id: 99 } }))
  return { default: { get, post, put: vi.fn(), patch: vi.fn(), delete: vi.fn() }, avatarUrl: () => null }
})

import api from '../../../lib/api'

function renderModal() {
  const store = configureStore({
    reducer: { auth: authSlice },
    preloadedState: { auth: { me: { id: 1, role: 'Member', full_name: 'דנה' } } as any },
  })
  render(
    <Provider store={store}>
      <CreateEventModal isOpen onClose={vi.fn()} initialEventType="task" onCreated={vi.fn()} />
    </Provider>,
  )
}

const submit = () => userEvent.click(screen.getByRole('button', { name: 'צור משימה' }))
const draftInput = () => screen.getByPlaceholderText('הוסף פריט לרשימה...')

describe('CreateEventModal checklist', () => {
  beforeEach(() => vi.clearAllMocks())

  it('shows the checklist section and sends items in order', async () => {
    renderModal()
    expect(screen.getByText('רשימת משימות')).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('כותרת'), 'עם צקליסט')
    await userEvent.type(draftInput(), 'א{Enter}')
    await userEvent.type(draftInput(), 'ב')
    await submit()
    await waitFor(() =>
      expect(api.post).toHaveBeenCalledWith('/tasks/', expect.objectContaining({ checklist_items: ['א', 'ב'] })),
    )
  })
})
