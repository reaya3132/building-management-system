/**
 * Linked tasks in the task details: display by permission, navigation, create,
 * link, unlink and every delete choice — plus the card badge. Also pins that the
 * surrounding page is never told "your task was deleted" about another task.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Provider } from 'react-redux'
import { configureStore } from '@reduxjs/toolkit'

import { TaskDetailPanel } from '../TaskDetailModal'
import LinkedTaskBadge from '../LinkedTaskBadge'
import authSlice from '../../../store/slices/authSlice'
import permissionsSlice from '../../../store/slices/permissionsSlice'

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), patch: vi.fn(), delete: vi.fn() }))
vi.mock('../../../lib/api', () => ({
  default: api, avatarUrl: () => null, fileAttachmentUrl: () => null,
  getBacklogTasks: vi.fn(), getSuperTasks: vi.fn(),
}))

const ME = { id: 1, role: 'Admin', full_name: 'מנהלת' }
const base = (id: number, title: string, extra = {}) => ({
  id, title, start_time: null, end_time: null, description: '', status: 'pending', event_type: 'task',
  assigned_to_user_id: 1, assigned_to_user_ids: [1], assignees: [{ user_id: 1, full_name: 'מנהלת' }],
  participants: [], labels: [], unique_tag: `t${id}`, recurrence_rule: '', task_kind: 'general',
  is_archived: false, is_linked: false, linked_tasks_count: 0, parent_task: null, parent_task_id: null,
  linked_tasks: [], can_unlink: false, can_add_linked: true, ...extra,
}) as any
const summary = (id: number, title: string, extra = {}) => ({
  id, title, status: 'in_progress', event_type: 'task', start_time: null, end_time: null,
  is_archived: false, assignees: [{ user_id: 2, full_name: 'דנה' }], can_unlink: true, ...extra,
})

let tasks: Record<number, any>
let candidates: any[]

beforeEach(() => {
  vi.clearAllMocks()
  vi.spyOn(window, 'confirm').mockReturnValue(true)
  tasks = {
    10: base(10, 'ראשית', { linked_tasks: [summary(11, 'מקושרת'), summary(12, 'של אחרת', { can_unlink: false })], linked_tasks_count: 2 }),
    11: base(11, 'מקושרת', { is_linked: true, parent_task_id: 10, parent_task: summary(10, 'ראשית'), can_unlink: true, can_add_linked: false }),
    20: base(20, 'רגילה'),
  }
  candidates = [summary(30, 'מועמדת')]
  api.get.mockImplementation(async (url: string) => {
    if (url.endsWith('/link-candidates')) return { data: candidates }
    if (url === '/users/for-tasks') return { data: [{ id: 1, full_name: 'מנהלת' }] }
    const match = url.match(/^\/tasks\/(\d+)$/)
    if (match) {
      if (!tasks[Number(match[1])]) throw new Error('404')
      return { data: tasks[Number(match[1])] }
    }
    return { data: [] }
  })
  api.put.mockResolvedValue({ data: {} })
  api.delete.mockResolvedValue({ data: null })
})

function renderPanel(taskId: number, props = {}, me: object = ME) {
  const callbacks = { onClose: vi.fn(), onTaskDeleted: vi.fn(), onTaskUpdated: vi.fn(), onTaskArchived: vi.fn(), onTasksChanged: vi.fn() }
  const store = configureStore({
    reducer: { auth: authSlice, permissions: permissionsSlice },
    preloadedState: { auth: { me } as any },
  })
  const ui = (extra = {}) => (
    <Provider store={store}><TaskDetailPanel taskId={taskId} {...callbacks} {...props} {...extra} /></Provider>
  )
  const view = render(ui())
  return { ...callbacks, rerender: (extra: object) => view.rerender(ui(extra)) }
}

const button = (name: RegExp | string) => screen.findByRole('button', { name })
const section = () => screen.findByRole('region', { name: 'משימות מקושרות' })

describe('display and navigation', () => {
  it('lists linked tasks and offers unlink only where the server allows it', async () => {
    renderPanel(10)
    const area = within(await section())
    expect(area.getAllByText(/בטיפול · דנה/)).toHaveLength(2)
    expect(area.getByRole('button', { name: 'נתק: מקושרת' })).toBeInTheDocument()
    expect(area.queryByRole('button', { name: 'נתק: של אחרת' })).not.toBeInTheDocument()
  })

  it('sorts archived linked tasks to the bottom and shows them muted, like the archive list', async () => {
    tasks[10].linked_tasks = [
      summary(13, 'בארכיון א', { is_archived: true }),
      summary(11, 'מקושרת'),
      summary(14, 'בארכיון ב', { is_archived: true }),
      summary(12, 'של אחרת', { can_unlink: false }),
    ]
    renderPanel(10)
    const area = within(await section())
    const rows = (await area.findAllByRole('listitem')).map((li) => li.textContent)
    // active tasks first (original relative order kept), archived ones last (same)
    expect(rows.map((t) => t?.includes('בארכיון') ? 'archived' : 'active')).toEqual([
      'active', 'active', 'archived', 'archived',
    ])
    const archivedRow = (await area.findAllByRole('listitem'))[2]
    expect(within(archivedRow).getByText('ארכיון')).toBeInTheDocument()
    expect(archivedRow.className).toMatch(/opacity-75/)
    const activeRow = (await area.findAllByRole('listitem'))[0]
    expect(within(activeRow).queryByText('ארכיון')).not.toBeInTheDocument()
    expect(activeRow.className).not.toMatch(/opacity-75/)
  })

  it('moves to a linked task and back; a linked task cannot get linked tasks', async () => {
    const user = userEvent.setup()
    renderPanel(10)
    await user.click(within(await section()).getByRole('button', { name: /^מקושרת/ }))
    expect(await screen.findByText('משימה ראשית:')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /צור משימה מקושרת|קשר משימה קיימת/ })).not.toBeInTheDocument()
    await user.click(await button('ראשית'))
    expect(await section()).toBeInTheDocument()
  })

  it('shows only a general indication for a hidden main task', async () => {
    tasks[11] = { ...tasks[11], parent_task: null, parent_task_id: null, can_unlink: false }
    renderPanel(11)
    expect(await screen.findByText('מקושרת למשימה ראשית')).toBeInTheDocument()
    expect(screen.queryByText('ראשית')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /נתק/ })).not.toBeInTheDocument()
  })

  it('offers no new links when the server does not allow them (archived / no permission)', async () => {
    tasks[10].can_add_linked = false
    renderPanel(10)
    expect(within(await section()).queryByRole('button', { name: /צור|קשר משימה/ })).not.toBeInTheDocument()
  })

  it('shows nothing for a collection task', async () => {
    tasks[10].task_kind = 'collection'
    renderPanel(10)
    await screen.findByText('ראשית')
    expect(screen.queryByRole('region', { name: 'משימות מקושרות' })).not.toBeInTheDocument()
  })

  it('keeps the link details when the page hands over a newer list row', async () => {
    const { rerender } = renderPanel(10)
    await section()
    const { linked_tasks, can_add_linked, ...row } = tasks[10]
    rerender({ initialTask: { ...row, title: 'ראשית מעודכנת' } })
    expect(await screen.findByText('ראשית מעודכנת')).toBeInTheDocument()
    expect(within(await section()).getByRole('button', { name: /^מקושרת/ })).toBeInTheDocument()
  })
})

describe('create, link and unlink', () => {
  it('creates a linked task with parent_task_id and refreshes', async () => {
    const user = userEvent.setup()
    api.post.mockImplementation(async () => {
      tasks[20] = { ...tasks[20], linked_tasks: [summary(40, 'חדשה')], linked_tasks_count: 1 }
      return { data: base(40, 'חדשה') }
    })
    const { onTasksChanged } = renderPanel(20)
    await user.click(await button('צור משימה מקושרת'))
    expect(await screen.findByText('משימה מקושרת חדשה', {}, { timeout: 30000 })).toBeInTheDocument()
    expect(screen.getByText(/מקושרת ל:/)).toHaveTextContent('רגילה')
    expect(screen.getByText(/מוקצים/)).toBeInTheDocument()
    expect(screen.queryByText(/משתתפים/)).not.toBeInTheDocument()   // like the board's form
    await user.type(screen.getByLabelText('כותרת'), 'חדשה')
    await user.click(document.querySelector('form button[type="submit"]') as HTMLElement)
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/tasks/', expect.objectContaining({
      title: 'חדשה', parent_task_id: 20, assigned_to_user_ids: [1], participant_ids: [],
    })))
    expect(await button(/^חדשה/)).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent('המשימה נוצרה וקושרה')
    expect(onTasksChanged).toHaveBeenCalled()
  })

  it('offers linking but not the create form inside the notification center', async () => {
    renderPanel(20, { embedded: true })
    expect(await button('קשר משימה קיימת')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'צור משימה מקושרת' })).not.toBeInTheDocument()
  })

  it('searches on the server, links the chosen task and refreshes', async () => {
    const user = userEvent.setup()
    const { onTasksChanged } = renderPanel(20)
    await user.click(await button('קשר משימה קיימת'))
    await user.click(await button('בחר משימה לקישור'))
    await user.type(screen.getByPlaceholderText('חפש...'), 'מוע')
    await waitFor(() => expect(api.get).toHaveBeenCalledWith('/tasks/20/link-candidates', { params: { q: 'מוע' } }))
    await user.click(await button(/· מועמדת/))
    candidates = []                                        // results change; the choice must survive
    await user.click(await button('קשר'))
    expect(api.put).toHaveBeenCalledWith('/tasks/30/parent', { parent_task_id: 20 })
    await waitFor(() => expect(onTasksChanged).toHaveBeenCalled())
  })

  it('shows the server error when linking is refused', async () => {
    const user = userEvent.setup()
    api.put.mockRejectedValue({ response: { data: { detail: 'המשימה כבר מקושרת' } } })
    const { onTasksChanged } = renderPanel(20)
    await user.click(await button('קשר משימה קיימת'))
    await user.click(await button('בחר משימה לקישור'))
    await user.click(await button(/· מועמדת/))
    await user.click(await button('קשר'))
    expect(await screen.findByRole('alert')).toHaveTextContent('המשימה כבר מקושרת')
    expect(onTasksChanged).not.toHaveBeenCalled()
  })

  it('unlinks from the main task and from the linked task, only after confirmation', async () => {
    const user = userEvent.setup()
    const { onTasksChanged } = renderPanel(10)
    vi.mocked(window.confirm).mockReturnValueOnce(false)
    await user.click(await button('נתק: מקושרת'))
    expect(api.delete).not.toHaveBeenCalled()
    await user.click(await button('נתק: מקושרת'))
    expect(api.delete).toHaveBeenCalledWith('/tasks/11/parent')
    await waitFor(() => expect(onTasksChanged).toHaveBeenCalledTimes(1))
    await user.click(within(await section()).getByRole('button', { name: /^מקושרת/ }))
    await user.click(await button('נתק: ראשית'))
    await waitFor(() => expect(api.delete).toHaveBeenCalledTimes(2))
    expect(api.delete).toHaveBeenLastCalledWith('/tasks/11/parent')
  })
})

describe('linking note', () => {
  it.each([
    ['Admin', false],
    ['Member', true],
  ])('%s: told that only an admin can unlink = %s', async (role, shown) => {
    const user = userEvent.setup()
    renderPanel(20, {}, { ...ME, role })
    await user.click(await button('קשר משימה קיימת'))
    expect(!!screen.queryByText('לאחר הקישור, רק מנהל יכול לנתק את המשימה.')).toBe(shown)
  })
})

describe('archive', () => {
  it.each(['pending', 'in_progress', 'pending_closure', 'completed'])(
    'is offered in status %s and runs once, only after confirmation', async (status) => {
      const user = userEvent.setup()
      tasks[20].status = status
      api.post.mockResolvedValue({ data: {} })
      const { onTaskArchived, onClose } = renderPanel(20)
      await user.click(await button('ארכב'))
      const panel = within(screen.getByRole('group', { name: 'אישור ארכוב' }))
      expect(panel.queryByText(/המשימות המקושרות לא יאורכבו/)).not.toBeInTheDocument()
      await user.click(panel.getByRole('button', { name: 'ביטול' }))
      expect(screen.queryByRole('group', { name: 'אישור ארכוב' })).not.toBeInTheDocument()
      expect(api.post).not.toHaveBeenCalled()
      await user.click(await button('ארכב'))
      await user.click(await button('כן, ארכב'))
      expect(api.post).toHaveBeenCalledTimes(1)
      expect(api.post).toHaveBeenCalledWith('/tasks/20/archive')
      await waitFor(() => expect(onClose).toHaveBeenCalled())
      expect(onTaskArchived).toHaveBeenCalledTimes(1)
    })

  it('"archive instead" also asks; one panel at a time; linked tasks are mentioned', async () => {
    const user = userEvent.setup()
    renderPanel(10)
    await section()
    await user.click(await button('מחק'))
    await user.click(await button('ארכב במקום'))
    expect(api.post).not.toHaveBeenCalled()
    expect(screen.getByText('המשימות המקושרות לא יאורכבו, והקשר אליהן יישמר.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'ארכב במקום' })).not.toBeInTheDocument()
    await user.click(await button('מחק'))
    expect(screen.queryByRole('group', { name: 'אישור ארכוב' })).not.toBeInTheDocument()
  })

  it('a failure is shown and the task stays open', async () => {
    const user = userEvent.setup()
    api.post.mockRejectedValue({ response: { data: { detail: 'המשימה כבר נמצאת בארכיון' } } })
    const { onTaskArchived, onClose } = renderPanel(20)
    await user.click(await button('ארכב'))
    await user.click(await button('כן, ארכב'))
    expect(await screen.findByRole('alert')).toHaveTextContent('המשימה כבר נמצאת בארכיון')
    expect(onTaskArchived).not.toHaveBeenCalled()
    expect(onClose).not.toHaveBeenCalled()
  })

  it('is not offered for an archived task or without edit permission', async () => {
    tasks[20].is_archived = true
    renderPanel(20)
    await screen.findByText('רגילה')
    expect(screen.queryByRole('button', { name: 'ארכב' })).not.toBeInTheDocument()
    renderPanel(10, {}, { id: 9, role: 'Member', full_name: 'אחרת' })
    await section()
    expect(screen.queryByRole('button', { name: 'ארכב' })).not.toBeInTheDocument()
  })
})

describe('delete', () => {
  const openDelete = async (user: ReturnType<typeof userEvent.setup>) => user.click(await button('מחק'))

  it.each([
    ['detach', 'מחק רק את הראשית ונתק את המקושרות'],
    ['delete', 'מחק את הראשית ואת כל המקושרות'],
  ])('main task: "%s"', async (mode, label) => {
    const user = userEvent.setup()
    const { onTaskDeleted, onTasksChanged, onClose } = renderPanel(10)
    await section()
    await openDelete(user)
    expect(screen.queryByRole('button', { name: 'מחק לצמיתות' })).not.toBeInTheDocument()
    await user.click(await button(label))
    expect(api.delete).toHaveBeenCalledWith('/tasks/10', { params: { linked: mode } })
    await waitFor(() => expect(onClose).toHaveBeenCalled())
    expect(onTaskDeleted).toHaveBeenCalledTimes(1)
    expect(onTasksChanged).toHaveBeenCalled()
  })

  it('an ordinary task keeps the existing delete', async () => {
    const user = userEvent.setup()
    const { onTaskDeleted } = renderPanel(20)
    await openDelete(user)
    await user.click(await button('מחק לצמיתות'))
    expect(api.delete).toHaveBeenCalledWith('/tasks/20')
    await waitFor(() => expect(onTaskDeleted).toHaveBeenCalled())
  })

  it('a 403 keeps the view open and shows the reason', async () => {
    const user = userEvent.setup()
    api.delete.mockRejectedValue({ response: { status: 403, data: { detail: 'אין לך הרשאה למחוק את כל המשימות המקושרות' } } })
    const { onTaskDeleted, onClose } = renderPanel(10)
    await section()
    await openDelete(user)
    await user.click(await button('מחק את הראשית ואת כל המקושרות'))
    expect(await screen.findByRole('alert')).toHaveTextContent('אין לך הרשאה')
    expect(onTaskDeleted).not.toHaveBeenCalled()
    expect(onClose).not.toHaveBeenCalled()
  })

  it('a task linked meanwhile (409) reloads and then offers the choice', async () => {
    const user = userEvent.setup()
    api.delete.mockImplementationOnce(async () => {
      tasks[20] = { ...tasks[20], linked_tasks: [summary(40, 'חדשה')], linked_tasks_count: 1 }
      throw { response: { status: 409, data: { detail: { code: 'linked_tasks_choice_required', message: 'יש לבחור' } } } }
    })
    renderPanel(20)
    await openDelete(user)
    await user.click(await button('מחק לצמיתות'))
    expect(await button('מחק רק את הראשית ונתק את המקושרות')).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent('יש לבחור')
  })

  it('deleting a linked task reached from its main task returns there', async () => {
    const user = userEvent.setup()
    const { onTaskDeleted, onTasksChanged, onClose } = renderPanel(10)
    await user.click(within(await section()).getByRole('button', { name: /^מקושרת/ }))
    await screen.findByText('משימה ראשית:')
    await openDelete(user)
    await user.click(await button('מחק לצמיתות'))
    expect(api.delete).toHaveBeenCalledWith('/tasks/11')
    expect(await section()).toBeInTheDocument()            // back on the main task
    expect(onTaskDeleted).not.toHaveBeenCalled()           // the page must not drop the main task
    expect(onClose).not.toHaveBeenCalled()
    expect(onTasksChanged).toHaveBeenCalled()
  })

  it.each([
    ['delete', 'מחק את הראשית ואת כל המקושרות', true],
    ['detach', 'מחק רק את הראשית ונתק את המקושרות', false],
  ])('main task reached from a linked one, "%s"', async (_mode, label, closes) => {
    const user = userEvent.setup()
    const { onTaskDeleted, onTasksChanged, onClose } = renderPanel(11)
    await user.click(await button('ראשית'))
    await section()
    await openDelete(user)
    await user.click(await button(label))
    await waitFor(() => expect(onTasksChanged).toHaveBeenCalled())
    expect(onTaskDeleted).toHaveBeenCalledTimes(closes ? 1 : 0)
    expect(onClose).toHaveBeenCalledTimes(closes ? 1 : 0)
  })
})

describe('LinkedTaskBadge', () => {
  it('marks a linked task, a main task with its count, and nothing otherwise', () => {
    const { rerender, container } = render(<LinkedTaskBadge task={{ is_linked: true, linked_tasks_count: 0 }} />)
    expect(screen.getByRole('img', { name: 'משימה מקושרת' })).toBeInTheDocument()
    rerender(<LinkedTaskBadge task={{ is_linked: false, linked_tasks_count: 3 }} />)
    expect(screen.getByRole('img', { name: 'משימה ראשית (3 מקושרות)' })).toHaveTextContent('3')
    rerender(<LinkedTaskBadge task={{ is_linked: false, linked_tasks_count: 0 }} />)
    expect(container).toBeEmptyDOMElement()
  })
})
