import { Link2, ListTree } from 'lucide-react'
import type { Task } from '../../pages/TaskCalendar'
import { linkedTaskLabel } from '../../lib/taskDisplay'

interface LinkedTaskBadgeProps {
  task: Pick<Task, 'is_linked' | 'linked_tasks_count'>
}

/**
 * סימון קטן בכרטיסי משימות: משימה מקושרת (אייקון קישור), או משימה ראשית
 * (אייקון עץ ומספר המשימות המקושרות שהמשתמש רשאי לראות).
 * הנתונים מגיעים עם רשימת המשימות עצמה — ללא קריאת API נוספת.
 */
export default function LinkedTaskBadge({ task }: LinkedTaskBadgeProps) {
  const label = linkedTaskLabel(task)
  if (!label) return null
  return (
    <span
      role="img"
      aria-label={label}
      title={label}
      className="flex-shrink-0 inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded text-[10px] font-medium bg-violet-100 dark:bg-violet-900/40 text-violet-700 dark:text-violet-300"
    >
      {task.is_linked ? (
        <Link2 className="w-3 h-3" />
      ) : (
        <>
          <ListTree className="w-3 h-3" />
          {task.linked_tasks_count}
        </>
      )}
    </span>
  )
}
