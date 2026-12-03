import { useState, useEffect } from 'react'
import { Navigate, useSearchParams } from 'react-router-dom'
import { motion, AnimatePresence } from 'framer-motion'
import { ClipboardList, Calendar, ListTodo, LayoutGrid, Archive } from 'lucide-react'
import { cn } from '../lib/utils'
import TaskBoard from '../components/task-management/TaskBoard'
import TaskCalendar from './TaskCalendar'
import TaskList from '../components/task-management/TaskList'
import ArchivedTasksList from '../components/task-management/ArchivedTasksList'
import SuperTasksPanel from '../components/task-management/SuperTasksPanel'
import BacklogTab from '../components/task-management/BacklogTab'
import { ToolbarSlot } from '../components/task-management/TaskToolbar'

type TabId = 'board' | 'calendar' | 'tasks' | 'backlog' | 'archive'

const TABS: { id: TabId; label: string; icon: typeof LayoutGrid }[] = [
  { id: 'board', label: 'לוח', icon: LayoutGrid },
  { id: 'calendar', label: 'יומן', icon: Calendar },
  { id: 'tasks', label: 'משימות', icon: ListTodo },
  { id: 'backlog', label: 'Backlog', icon: ListTodo },
  { id: 'archive', label: 'ארכיון', icon: Archive },
]

export default function TaskManagement() {
  const [searchParams, setSearchParams] = useSearchParams()
  const tabParam = searchParams.get('tab') as TabId | null
  const [activeTab, setActiveTab] = useState<TabId>(
    () => (tabParam && TABS.some((t) => t.id === tabParam) ? tabParam : 'board')
  )
  // The active tab renders its toolbar into this element, inside the sticky header.
  const [toolbarSlot, setToolbarSlot] = useState<HTMLDivElement | null>(null)
  useEffect(() => {
    if (tabParam && TABS.some((t) => t.id === tabParam)) {
      setActiveTab(tabParam)
    }
  }, [tabParam])

  // The messages tab became the notification center: old links land there.
  if ((tabParam as string | null) === 'messages') return <Navigate to="/notifications" replace />

  return (
    <div className="task-management-page min-h-screen bg-[#f0f4f8] dark:bg-[#0f1419]" dir="rtl">
      <div className="max-w-[1680px] mx-auto px-4 sm:px-6 pb-3 sm:pb-4">
        {/* Sticky header. The negative offsets cancel the padding of the app's scroll area;
            on phones the larger one also lets the title row scroll away. */}
        <div className="sticky -top-16 sm:-top-4 lg:-top-6 z-[15] space-y-3 py-3 bg-[#f0f4f8] dark:bg-[#0f1419]">
          {/* Title row: page title at the start, super-tasks panel at the end */}
          <header className="flex h-9 items-center justify-between gap-3">
            <div className="flex items-center gap-2.5 min-w-0">
              <div className="flex items-center justify-center w-9 h-9 shrink-0 rounded-xl bg-gradient-to-br from-violet-500 to-fuchsia-500 text-white shadow-sm">
                <ClipboardList className="w-5 h-5" strokeWidth={2.25} />
              </div>
              <h1 className="text-lg sm:text-xl font-bold text-gray-900 dark:text-white tracking-tight truncate">
                ניהול משימות
              </h1>
            </div>
            <SuperTasksPanel />
          </header>

          {/* Navigation row: always below the title, on every screen width */}
          <div className="border-b border-gray-200 dark:border-gray-700">
            <nav aria-label="תצוגות ניהול משימות" className="-mb-px flex gap-1 overflow-x-auto">
              {TABS.map((tab) => {
                const Icon = tab.icon
                const active = activeTab === tab.id
                return (
                  <button
                    key={tab.id}
                    type="button"
                    aria-current={active ? 'page' : undefined}
                    onClick={() => {
                      setActiveTab(tab.id)
                      setSearchParams({ tab: tab.id }, { replace: true })
                    }}
                    className={cn(
                      'inline-flex items-center gap-2 whitespace-nowrap px-3 sm:px-4 py-2.5 rounded-t-lg text-sm font-semibold border-b-2 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-violet-500/50',
                      active
                        ? 'border-violet-600 bg-violet-100 dark:bg-violet-900/30 text-violet-800 dark:text-violet-200'
                        : 'border-transparent text-gray-900 dark:text-gray-100 hover:bg-white dark:hover:bg-gray-800 hover:border-gray-300 dark:hover:border-gray-600'
                    )}
                  >
                    <Icon className="w-4 h-4" strokeWidth={2.25} />
                    {tab.label}
                  </button>
                )
              })}
            </nav>
          </div>

          <div ref={setToolbarSlot} className="empty:hidden" />
        </div>

        {/* Tab Content */}
        <div className="min-h-[400px]">
          <ToolbarSlot value={toolbarSlot}>
            <AnimatePresence mode="wait">
              {activeTab === 'board' && (
                <motion.div
                  key="board"
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -8 }}
                  transition={{ duration: 0.2 }}
                >
                  <TaskBoard />
                </motion.div>
              )}
              {activeTab === 'calendar' && (
                <motion.div
                  key="calendar"
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -8 }}
                  transition={{ duration: 0.2 }}
                >
                  <TaskCalendar embedded />
                </motion.div>
              )}
              {activeTab === 'tasks' && (
                <motion.div
                  key="tasks"
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -8 }}
                  transition={{ duration: 0.2 }}
                >
                  <TaskList />
                </motion.div>
              )}
              {activeTab === 'backlog' && (
                <motion.div
                  key="backlog"
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -8 }}
                  transition={{ duration: 0.2 }}
                >
                  <BacklogTab />
                </motion.div>
              )}
              {activeTab === 'archive' && (
                <motion.div
                  key="archive"
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -8 }}
                  transition={{ duration: 0.2 }}
                >
                  <ArchivedTasksList />
                </motion.div>
              )}
            </AnimatePresence>
          </ToolbarSlot>
        </div>
      </div>
    </div>
  )
}
