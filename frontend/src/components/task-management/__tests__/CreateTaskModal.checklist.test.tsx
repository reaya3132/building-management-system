/**
 * CreateTaskModal — the shared TaskChecklist (draft mode) lets items be added
 * while creating a task; they are sent in the create payload (`checklist_items`).
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Provider } from 'react-redux'
import { configureStore } from '@reduxjs/toolkit'

import CreateTaskModal from '../CreateTaskModal'
import authSlice from '../../../store/slices/authSlice'

vi.mock('../../../lib/api', () => {
  const post = vi.fn(() => Promise.resolve({ data: { id: 99 } }))
  return {
    default: { get: vi.fn(() => Promise.resolve({ data: [] })), post, put: vi.fn(), patch: vi.fn(), delete: vi.fn() },
    avatarUrl: () => null,
  }
})

import api from '../../../lib/api'

function renderModal() {
  const store = configureStore({
    reducer: { auth: authSlice },
    preloadedState: { auth: { me: { id: 1, role: 'Member', full_name: 'דנה' } } as any },
  })
  render(
    <Provider store={store}>
      <CreateTaskModal
        isOpen
        onClose={vi.fn()}
        users={[{ id: 1, full_name: 'דנה' }]}
        taskLabels={[]}
        defaultBacklog
        onCreated={vi.fn()}
      />
    </Provider>,
  )
}

const submit = () => userEvent.click(screen.getByRole('button', { name: 'צור משימה' }))
const draftInput = () => screen.getByPlaceholderText('הוסף פריט לרשימה...')

describe('CreateTaskModal checklist', () => {
  beforeEach(() => vi.clearAllMocks())

  it('shows the same checklist section as an existing task', () => {
    renderModal()
    expect(screen.getByText('רשימת משימות')).toBeInTheDocument()
    expect(screen.getByText(/אין פריטים/)).toBeInTheDocument()
  })

  it('sends added items in order; Enter adds without submitting', async () => {
    renderModal()
    await userEvent.type(screen.getByLabelText('כותרת'), 'עם צקליסט')
    await userEvent.type(draftInput(), 'ראשון{Enter}')
    await userEvent.type(draftInput(), 'שני{Enter}')
    expect(api.post).not.toHaveBeenCalled()
    expect(screen.getByText('ראשון')).toBeInTheDocument()
    await submit()
    await waitFor(() =>
      expect(api.post).toHaveBeenCalledWith('/tasks/', expect.objectContaining({ checklist_items: ['ראשון', 'שני'] })),
    )
  })

  it('includes a half-typed item and supports removing an item', async () => {
    renderModal()
    await userEvent.type(screen.getByLabelText('כותרת'), 'x')
    await userEvent.type(draftInput(), 'למחיקה{Enter}')
    await userEvent.click(screen.getByTitle('מחק פריט'))
    await userEvent.type(draftInput(), 'נשאר בשדה')
    await submit()
    await waitFor(() =>
      expect(api.post).toHaveBeenCalledWith('/tasks/', expect.objectContaining({ checklist_items: ['נשאר בשדה'] })),
    )
  })

  it('sends an empty list when no items were added', async () => {
    renderModal()
    await userEvent.type(screen.getByLabelText('כותרת'), 'x')
    await submit()
    await waitFor(() =>
      expect(api.post).toHaveBeenCalledWith('/tasks/', expect.objectContaining({ checklist_items: [] })),
    )
  })
})
