import { Suspense, lazy, useEffect, useState } from 'react'
import { Archive, CornerUpRight, Link2, ListTree, Plus, Unlink } from 'lucide-react'
import { useSelector } from 'react-redux'
import type { RootState } from '../../store'
import api from '../../lib/api'
import { extractErrorMessage } from '../../lib/apiError'
import { formatTaskCode } from '../../lib/taskCode'
import { cn } from '../../lib/utils'
import type { LinkedTaskSummary, Task, TaskStatus } from '../../pages/TaskCalendar'
import { PermissionGuard } from '../ui/PermissionGuard'
import SearchableSelect from './SearchableSelect'

// The same form as "new task" on the board and the list; loaded only when
// "create" is clicked (the notification center never offers it).
const CreateEventModal = lazy(() => import('./CreateEventModal'))

const SEARCH_DEBOUNCE_MS = 250

const ACTION_BUTTON =
  'inline-flex items-center gap-1 px-2 py-1 text-xs border border-gray-300 dark:border-gray-600 rounded-lg ' +
  'bg-white dark:bg-gray-700 text-gray-700 dark:text-gray-300 hover:bg-gray-50 dark:hover:bg-gray-600 disabled:opacity-50'

interface LinkedTasksSectionProps {
  /** Full task details (GET /tasks/{id}), including the link fields. */
  task: Task
  statusLabels: Record<TaskStatus, string>
  /** Show another task (the main task / a linked task) in the same view. */
  onNavigate: (taskId: number) => void
  /** A link was added or removed: reload the task and the surrounding lists. */
  onChanged: () => void
  /** Inside the notification center no form modal may be opened (no "create"). */
  embedded?: boolean
}

function summaryDate(task: LinkedTaskSummary): string | null {
  const value = task.end_time ?? task.start_time
  return value ? new Date(value).toLocaleDateString('he-IL') : null
}

/**
 * The link area of a task's details. A linked task shows its main task; any other
 * task shows its linked tasks. What is listed and which actions are offered comes
 * from the server (``can_add_linked`` / ``can_unlink``), which also enforces it.
 */
export default function LinkedTasksSection({
  task,
  statusLabels,
  onNavigate,
  onChanged,
  embedded = false,
}: LinkedTasksSectionProps) {
  const isAdmin = useSelector((state: RootState) => state.auth.me?.role === 'Admin')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [showCreate, setShowCreate] = useState(false)
  const [showPicker, setShowPicker] = useState(false)
  const [query, setQuery] = useState('')
  const [candidates, setCandidates] = useState<LinkedTaskSummary[]>([])
  const [candidatesLoading, setCandidatesLoading] = useState(false)
  const [selected, setSelected] = useState<LinkedTaskSummary | null>(null)

  // The server returns at most 20 candidates, so the search runs there.
  useEffect(() => {
    if (!showPicker) return
    let cancelled = false
    setCandidatesLoading(true)
    const timer = window.setTimeout(async () => {
      try {
        const { data } = await api.get<LinkedTaskSummary[]>(`/tasks/${task.id}/link-candidates`, {
          params: query.trim() ? { q: query.trim() } : {},
        })
        if (!cancelled) setCandidates(data)
      } catch (err) {
        if (!cancelled) {
          setCandidates([])
          setError(extractErrorMessage(err, 'שגיאה בטעינת המשימות'))
        }
      } finally {
        if (!cancelled) setCandidatesLoading(false)
      }
    }, query ? SEARCH_DEBOUNCE_MS : 0)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [showPicker, query, task.id])

  const closePicker = () => {
    setShowPicker(false)
    setSelected(null)
    setQuery('')
  }

  const run = async (action: () => Promise<unknown>, fallback: string) => {
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      await action()
      return true
    } catch (err) {
      setError(extractErrorMessage(err, fallback))
      return false
    } finally {
      setBusy(false)
    }
  }

  const unlink = async (linkedTaskId: number) => {
    if (!window.confirm('לנתק את הקשר בין המשימות? שתי המשימות יישארו במערכת.')) return
    if (await run(() => api.delete(`/tasks/${linkedTaskId}/parent`), 'שגיאה בניתוק הקשר')) onChanged()
  }

  const linkSelected = async () => {
    if (!selected) return
    const ok = await run(
      () => api.put(`/tasks/${selected.id}/parent`, { parent_task_id: task.id }),
      'שגיאה בקישור המשימה',
    )
    if (ok) {
      closePicker()
      onChanged()
    }
  }

  const openCreate = () => {
    closePicker()
    setShowCreate(true)
  }

  const feedback = (
    <>
      {error && <p role="alert" className="text-sm text-red-600 dark:text-red-400">{error}</p>}
      {notice && <p role="status" className="text-sm text-gray-600 dark:text-gray-400">{notice}</p>}
    </>
  )

  const unlinkButton = (linkedTaskId: number, name: string) => (
    <button
      type="button"
      onClick={() => unlink(linkedTaskId)}
      disabled={busy}
      className={ACTION_BUTTON}
      aria-label={`נתק: ${name}`}
    >
      <Unlink className="w-3.5 h-3.5" /> נתק
    </button>
  )

  // ── A linked task: only its main task ──────────────────────────────────────
  if (task.is_linked) {
    const parent = task.parent_task
    return (
      <div className="space-y-1">
        <div className="flex items-center gap-2 rounded-lg border border-violet-200 dark:border-violet-800 bg-violet-50 dark:bg-violet-900/20 px-3 py-2 text-sm">
          <Link2 className="w-4 h-4 flex-shrink-0 text-violet-600 dark:text-violet-300" />
          {parent ? (
            <>
              <span className="flex-shrink-0 text-gray-600 dark:text-gray-400">משימה ראשית:</span>
              <button
                type="button"
                onClick={() => onNavigate(parent.id)}
                className="flex-1 min-w-0 inline-flex items-center gap-1 text-right font-medium text-violet-700 dark:text-violet-300 hover:underline"
              >
                <span className="truncate">{parent.title}</span>
                <CornerUpRight className="w-3.5 h-3.5 flex-shrink-0" />
              </button>
              {task.can_unlink && unlinkButton(task.id, parent.title)}
            </>
          ) : (
            <span className="text-gray-600 dark:text-gray-400">מקושרת למשימה ראשית</span>
          )}
        </div>
        {feedback}
      </div>
    )
  }

  // ── Any other task: its linked tasks ───────────────────────────────────────
  // Active tasks first, archived ones last (like the archive list elsewhere) —
  // a stable sort, so the order within each group is unchanged.
  const linked = [...(task.linked_tasks ?? [])].sort(
    (a, b) => Number(a.is_archived) - Number(b.is_archived),
  )
  if (linked.length === 0 && !task.can_add_linked && !error && !notice) return null

  // Keep the chosen task selectable (and its title shown) when the results change.
  const options = (selected && !candidates.some((c) => c.id === selected.id) ? [selected, ...candidates] : candidates)
    .map((c) => ({ id: c.id, label: `${formatTaskCode(c.id)} · ${c.title}` }))

  return (
    <section
      aria-label="משימות מקושרות"
      className="space-y-2 rounded-lg border border-violet-200 dark:border-violet-800 bg-violet-50/40 dark:bg-violet-900/10 p-3"
    >
      <div className="flex flex-wrap items-center gap-2">
        <p className="flex items-center gap-1 text-sm font-medium text-violet-700 dark:text-violet-300">
          <ListTree className="w-4 h-4" /> משימות מקושרות
          {linked.length > 0 && <span className="text-gray-500 dark:text-gray-400">({linked.length})</span>}
        </p>
        {task.can_add_linked && (
          <div className="flex flex-wrap gap-1.5 ms-auto">
            {!embedded && (
              <PermissionGuard action="write" resource="task">
                <button type="button" onClick={openCreate} disabled={busy} className={ACTION_BUTTON}>
                  <Plus className="w-3.5 h-3.5" /> צור משימה מקושרת
                </button>
              </PermissionGuard>
            )}
            <button
              type="button"
              onClick={() => (showPicker ? closePicker() : setShowPicker(true))}
              disabled={busy}
              aria-expanded={showPicker}
              className={ACTION_BUTTON}
            >
              <Link2 className="w-3.5 h-3.5" /> קשר משימה קיימת
            </button>
          </div>
        )}
      </div>

      {showPicker && task.can_add_linked && (
        <div className="flex items-start gap-2">
          <div className="flex-1 min-w-0">
            <SearchableSelect
              options={options}
              value={selected?.id ?? null}
              onChange={(id) => setSelected(candidates.find((c) => c.id === id) ?? (selected?.id === id ? selected : null))}
              placeholder="בחר משימה לקישור"
              ariaLabel="בחר משימה לקישור"
              onSearch={setQuery}
              searching={candidatesLoading}
            />
          </div>
          <button
            type="button"
            onClick={linkSelected}
            disabled={!selected || busy}
            className="px-3 py-1.5 text-sm bg-blue-600 hover:bg-blue-700 text-white rounded-lg disabled:opacity-50"
          >
            {busy ? 'מקשר...' : 'קשר'}
          </button>
          <button
            type="button"
            onClick={closePicker}
            disabled={busy}
            className="px-3 py-1.5 text-sm bg-gray-200 dark:bg-gray-600 rounded-lg hover:bg-gray-300 dark:hover:bg-gray-500"
          >
            ביטול
          </button>
        </div>
      )}

      {showPicker && task.can_add_linked && !isAdmin && (
        <p className="text-xs text-gray-500 dark:text-gray-400">לאחר הקישור, רק מנהל יכול לנתק את המשימה.</p>
      )}

      {feedback}

      {linked.length > 0 && (
        <ul className="divide-y divide-gray-100 dark:divide-gray-700 rounded-lg border border-gray-200 dark:border-gray-600">
          {linked.map((item) => {
            const date = summaryDate(item)
            const names = item.assignees.map((a) => a.full_name).join(', ')
            return (
              <li
                key={item.id}
                className={cn(
                  'flex items-center gap-2 px-3 py-2',
                  item.is_archived && 'bg-amber-50/60 dark:bg-amber-900/10 opacity-75',
                )}
              >
                <button
                  type="button"
                  onClick={() => onNavigate(item.id)}
                  className="flex-1 min-w-0 text-right group"
                >
                  <span className="flex items-center gap-1.5 min-w-0">
                    <span className="truncate text-sm font-medium text-gray-900 dark:text-gray-100 group-hover:underline">
                      {item.title}
                    </span>
                    {item.is_archived && (
                      <span className="flex-shrink-0 inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded text-[10px] font-medium bg-amber-200 dark:bg-amber-800/50 text-amber-800 dark:text-amber-300">
                        <Archive className="w-2.5 h-2.5" />
                        ארכיון
                      </span>
                    )}
                  </span>
                  <span className="block truncate text-xs text-gray-500 dark:text-gray-400">
                    {[statusLabels[item.status], names, date].filter(Boolean).join(' · ')}
                  </span>
                </button>
                {item.can_unlink && unlinkButton(item.id, item.title)}
              </li>
            )
          })}
        </ul>
      )}

      {showCreate && (
        <Suspense fallback={<p className="text-sm text-gray-500 dark:text-gray-400">טוען...</p>}>
          <CreateEventModal
            isOpen
            onClose={() => setShowCreate(false)}
            initialEventType="task"
            parentTask={task}
            onCreated={() => {
              setError(null)
              setNotice('המשימה נוצרה וקושרה. ברשימה מוצגות רק משימות שיש לך הרשאה לצפות בהן.')
              onChanged()
            }}
          />
        </Suspense>
      )}
    </section>
  )
}
