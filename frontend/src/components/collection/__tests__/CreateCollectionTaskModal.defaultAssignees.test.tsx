import { describe, expect, it, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import { Provider } from 'react-redux'
import { configureStore } from '@reduxjs/toolkit'
import authReducer from '../../../store/slices/authSlice'

const users = [
  { id: 5, full_name: 'בודק' },
  { id: 6, full_name: 'דנה ברירת מחדל' },
  { id: 7, full_name: 'יוסי ברירת מחדל' },
]

vi.mock('../../../lib/collectionApi', () => ({
  CollectionAPI: {
    vatRate: vi.fn(async () => '0.1800'),
    projectOptions: vi.fn(async () => []),
    defaultAssignees: vi.fn(),
    create: vi.fn(),
  },
}))
vi.mock('../../../lib/api', () => ({
  default: { get: vi.fn(async () => ({ data: users })) },
  avatarUrl: (p: string | null) => p,
  fileAttachmentUrl: (p: string | null) => p,
}))

import CreateCollectionTaskModal from '../CreateCollectionTaskModal'
import { CollectionAPI } from '../../../lib/collectionApi'

function renderCreate() {
  const store = configureStore({
    reducer: { auth: authReducer },
    preloadedState: { auth: { me: { id: 5, role: 'Member', full_name: 'בודק' } } as any },
  })
  render(
    <Provider store={store}>
      <CreateCollectionTaskModal isOpen onClose={vi.fn()} defaultMonth="2026-10-01" onCreated={vi.fn()} />
    </Provider>
  )
}

describe('CreateCollectionTaskModal default assignees', () => {
  beforeEach(() => vi.clearAllMocks())

  it('pre-selects the configured default assignees next to the current user', async () => {
    vi.mocked(CollectionAPI.defaultAssignees).mockResolvedValue([
      { id: 6, full_name: 'דנה ברירת מחדל' },
      { id: 7, full_name: 'יוסי ברירת מחדל' },
    ])
    renderCreate()
    expect(await screen.findByText('דנה ברירת מחדל')).toBeInTheDocument()
    expect(screen.getByText('יוסי ברירת מחדל')).toBeInTheDocument()
    // The current user stays the first (primary) assignee.
    expect(screen.getByText('ראשי').parentElement).toHaveTextContent('בודק')
  })

  it('does not duplicate the current user when they are also a default', async () => {
    vi.mocked(CollectionAPI.defaultAssignees).mockResolvedValue([{ id: 5, full_name: 'בודק' }])
    renderCreate()
    await screen.findByText('ראשי')
    expect(screen.getAllByText('בודק')).toHaveLength(1)
  })

  it('still opens with only the current user when the lookup fails', async () => {
    vi.mocked(CollectionAPI.defaultAssignees).mockRejectedValue(new Error('boom'))
    renderCreate()
    expect(await screen.findByText('ראשי')).toBeInTheDocument()
    expect(screen.queryByText('דנה ברירת מחדל')).not.toBeInTheDocument()
  })
})
