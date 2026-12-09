/** TaskChecklist in draft mode (no taskId): edits stay local, nothing hits the API. */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { useState } from 'react'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

import TaskChecklist from '../TaskChecklist'

vi.mock('../../../lib/apiClient', () => ({
  TaskChecklistAPI: { list: vi.fn(), create: vi.fn(), update: vi.fn(), delete: vi.fn() },
}))
vi.mock('../../../lib/api', () => ({ avatarUrl: () => null }))

import { TaskChecklistAPI } from '../../../lib/apiClient'

function Harness({ onChange }: { onChange: (items: string[]) => void }) {
  const [items, setItems] = useState<string[]>([])
  return (
    <TaskChecklist
      canEdit
      draftItems={items}
      onDraftChange={(next) => { setItems(next); onChange(next) }}
    />
  )
}

describe('TaskChecklist draft mode', () => {
  beforeEach(() => vi.clearAllMocks())

  it('adds, edits and deletes items without calling the API', async () => {
    const onChange = vi.fn()
    render(<Harness onChange={onChange} />)
    expect(screen.getByText(/אין פריטים/)).toBeInTheDocument()

    await userEvent.type(screen.getByPlaceholderText('הוסף פריט לרשימה...'), 'אחד{Enter}')
    await userEvent.type(screen.getByPlaceholderText('הוסף פריט לרשימה...'), 'שניים{Enter}')
    expect(onChange).toHaveBeenLastCalledWith(['אחד', 'שניים'])

    await userEvent.click(screen.getAllByTitle('ערוך טקסט')[0])
    const editor = screen.getByDisplayValue('אחד')
    await userEvent.clear(editor)
    await userEvent.type(editor, 'אחד מעודכן{Enter}')
    expect(onChange).toHaveBeenLastCalledWith(['אחד מעודכן', 'שניים'])

    await userEvent.click(screen.getAllByTitle('מחק פריט')[1])
    expect(onChange).toHaveBeenLastCalledWith(['אחד מעודכן'])

    expect(TaskChecklistAPI.list).not.toHaveBeenCalled()
    expect(TaskChecklistAPI.create).not.toHaveBeenCalled()
    expect(TaskChecklistAPI.update).not.toHaveBeenCalled()
    expect(TaskChecklistAPI.delete).not.toHaveBeenCalled()
  })

  it('hides completion and assignment controls', async () => {
    render(<Harness onChange={vi.fn()} />)
    await userEvent.type(screen.getByPlaceholderText('הוסף פריט לרשימה...'), 'פריט{Enter}')
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument()
    expect(screen.queryByTitle('הקצה למשתמש')).not.toBeInTheDocument()
  })
})
