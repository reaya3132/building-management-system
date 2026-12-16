import React from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import { Link, useLocation } from 'react-router-dom'
import {
  LayoutDashboard,
  FolderOpen,
  BarChart3,
  Settings,
  X,
  ChevronLeft,
  ChevronRight,
  FileText,
  Building2,
  UserCog,
  Activity,
  Receipt,
  ClipboardList,
  Bell,
  BookOpen,
  Package,
  SlidersHorizontal,
  Wallet,
  Scale,
  ListChecks,
  Moon,
  Sun
} from 'lucide-react'
import { useTheme } from '../../contexts/ThemeContext'
import { useInventorySettings } from '../../contexts/InventorySettingsContext'
import { cn } from '../../lib/utils'
import { useSelector } from 'react-redux'
import type { RootState } from '../../store'
import { NO_PROJECT_ROLES, type Permission, type ProjectRoleAssignment } from '../../store/slices/permissionsSlice'
import { CHECKLIST_RESOURCES } from '../../lib/reportCatalogApi'
import { PROJECT_MANAGER_ROLE, REPORTS_RESOURCE } from '../../lib/periodicReportsApi'
import { Logo } from './Logo'

interface NavigationItem {
  name: string
  href: string
  icon: React.ComponentType<{ className?: string; strokeWidth?: number }>
  description: string
  adminOnly?: boolean
  /** Listed under the "כללי" heading instead of "תפריט". */
  general?: boolean
  /** Shown when the user has any permission on the resource (or on any of the list),
   *  or holds the project role (e.g. ProjectManager) in at least one project. */
  permission?: { resource: string | string[]; projectRole?: string }
  settingsHref?: string
  onSettingsClick?: () => void
}

interface SidebarProps {
  isCollapsed: boolean
  onToggle: () => void
}

const ALL_NAVIGATION_ITEMS: NavigationItem[] = [
  {
    name: 'לוח בקרה',
    href: '/dashboard',
    icon: LayoutDashboard,
    description: 'סקירה כללית של הפרויקטים',
    permission: { resource: 'dashboard' }
  },
  {
    // Every signed-in user's own notifications: no permission needed.
    name: 'מרכז עדכונים',
    href: '/notifications',
    icon: Bell,
    description: 'כל העדכונים וההתראות שלך',
  },
  {
    name: 'פרויקטים',
    href: '/projects',
    icon: FolderOpen,
    description: 'ניהול פרויקטים ותת-פרויקטים',
    permission: { resource: 'project' },
    settingsHref: '/projects/settings'
  },
  {
    name: 'ייצוא נתונים',
    href: '/reports',
    icon: BarChart3,
    description: 'ייצוא נתונים פיננסיים',
    permission: { resource: 'report' }
  },
  {
    name: 'הצעות מחיר',
    href: '/price-quotes',
    icon: Receipt,
    description: 'בניית הצעות מחיר והמרה לפרויקטים',
    permission: { resource: 'quote' },
    settingsHref: '/price-quotes/settings'
  },
  {
    name: 'ניהול משימות',
    href: '/task-management',
    icon: ClipboardList,
    description: 'לוח, יומן, משימות והודעות',
    permission: { resource: 'task' }
  },
  {
    name: 'גבייה',
    href: '/collection-tasks',
    icon: Wallet,
    description: 'משימות גבייה לפי חודש חיוב',
    permission: { resource: 'collection_task' }
  },
  {
    name: 'הליכים משפטיים',
    href: '/legal-proceedings',
    icon: Scale,
    description: 'ניהול הליכים משפטיים',
    permission: { resource: 'legal_proceeding' }
  },
  {
    name: 'דוחות',
    href: '/periodic-reports',
    icon: FileText,
    description: 'דוחות תקופתיים לפי פרויקט ותיקייה',
    permission: { resource: REPORTS_RESOURCE, projectRole: PROJECT_MANAGER_ROLE }
  },
  {
    name: 'צ׳קליסטים',
    href: '/report-catalog',
    icon: ListChecks,
    description: 'ניהול צ׳קליסטים',
    permission: { resource: CHECKLIST_RESOURCES }
  },
  {
    name: 'דלפק הבניין',
    href: '/building-reception',
    icon: Building2,
    description: 'בניינים, דירות, מפתחות ומשלוחים',
    permission: { resource: 'building_reception' }
  },
  {
    name: 'ניהול מלאי',
    href: '/inventory',
    icon: Package,
    description: 'ציוד, מחסנים ומלאי',
  },
  {
    name: 'היסטורית פעילות',
    href: '/audit-logs',
    general: true,
    icon: Activity,
    description: 'מעקב אחר כל הפעולות במערכת',
    permission: { resource: 'audit_log' }
  },
  {
    name: 'ניהול מנהלים',
    href: '/admin-management',
    general: true,
    icon: UserCog,
    description: 'ניהול מנהלי מערכת נוספים',
    adminOnly: true
  },
  {
    name: 'ניהול משתמשים',
    href: '/users',
    general: true,
    icon: UserCog,
    description: 'ניהול משתמשי המערכת והרשאות',
    adminOnly: true
  },
  {
    name: 'הגדרות',
    href: '/settings',
    general: true,
    icon: Settings,
    description: 'אזור אישי, הגדרות מערכת ומשתמש'
  }
]

function filterNavigationItems(
  items: NavigationItem[],
  userRole: string | undefined,
  permissions: Permission[],
  projectRoles: ProjectRoleAssignment[] = []
): NavigationItem[] {
  const isAdmin = userRole === 'Admin'

  return items.filter((item) => {
    if (item.adminOnly) return isAdmin
    if (!item.permission) return true
    if (isAdmin) return true

    const resources = ([] as string[]).concat(item.permission.resource)
    const role = item.permission.projectRole
    return permissions.some(p => resources.includes(p.resource_type))
      || (role !== undefined && projectRoles.some(r => r.role === role))
  })
}

/** Unread notifications of every module (the server counts up to 1000). */
function useNotificationUnread(): number {
  return useSelector((state: RootState) => state.notifications.unreadCount)
}

/** The nav badge text: only the notification center has one (999+). */
export function navBadge(href: string, notificationUnread: number): string | null {
  if (href === '/notifications' && notificationUnread > 0) {
    return notificationUnread > 999 ? '999+' : String(notificationUnread)
  }
  return null
}

const itemClass = (isActive: boolean, isCollapsed = false) => cn(
  "w-full flex items-center gap-3 px-3 py-1.5 rounded-full text-[15px] font-normal transition-colors duration-200",
  isCollapsed && "justify-center",
  isActive
    ? "bg-blue-50 dark:bg-blue-400/10 text-blue-700 dark:text-blue-300 font-medium"
    : "text-gray-600 dark:text-gray-300 hover:bg-gray-50 dark:hover:bg-gray-800 hover:text-gray-900 dark:hover:text-white"
)

function SectionTitle({ title, isCollapsed }: { title: string; isCollapsed: boolean }) {
  if (isCollapsed) return <div className="mx-3 my-2 border-t border-gray-200 dark:border-gray-700" />
  return (
    <div className="px-3 pt-5 first:pt-2 pb-1 text-xs font-semibold tracking-wider text-gray-600 dark:text-gray-400">
      {title}
    </div>
  )
}

interface SidebarNavProps {
  isCollapsed?: boolean
  /** Touch screens have no hover, so the settings buttons are always shown. */
  isMobile?: boolean
  onNavigate?: () => void
}

/** The menu itself, shared by the desktop and the mobile sidebar. */
function SidebarNav({ isCollapsed = false, isMobile = false, onNavigate }: SidebarNavProps) {
  const location = useLocation()
  const { theme, toggleTheme } = useTheme()
  const me = useSelector((state: RootState) => state.auth.me)
  const notificationUnread = useNotificationUnread()
  const permissions = useSelector((state: RootState) => state.permissions.permissions)
  const projectRoles = useSelector((state: RootState) => state.permissions.projectRoles ?? NO_PROJECT_ROLES)
  const { open: openInventorySettings } = useInventorySettings()
  const navigationItems = filterNavigationItems(ALL_NAVIGATION_ITEMS, me?.role, permissions, projectRoles)
    .map(item => item.href === '/inventory' ? { ...item, onSettingsClick: openInventorySettings } : item)

  const renderItem = (item: NavigationItem) => {
    const isActive = location.pathname === item.href || (item.href !== '/' && location.pathname.startsWith(item.href + '/'))
    const Icon = item.icon
    const badge = navBadge(item.href, notificationUnread)
    const settingsActive = item.settingsHref ? location.pathname.startsWith(item.settingsHref) : false
    const hasSettings = !isCollapsed && Boolean(item.settingsHref || item.onSettingsClick)

    const settingsClass = cn(
      "absolute left-1.5 top-1/2 -translate-y-1/2 p-1.5 rounded-full transition-all",
      !isMobile && !settingsActive && "opacity-0 group-hover/nav:opacity-100 focus-visible:opacity-100",
      isActive
        ? cn("text-blue-400 dark:text-blue-300 hover:bg-blue-100 dark:hover:bg-blue-400/20", settingsActive && "bg-blue-100 dark:bg-blue-400/20")
        : "text-gray-400 dark:text-gray-500 hover:text-gray-700 dark:hover:text-gray-200 hover:bg-gray-200 dark:hover:bg-gray-700"
    )

    return (
      <div key={item.name} className="relative group/nav">
        <Link
          to={item.href}
          onClick={onNavigate}
          title={isCollapsed ? `${item.name} – ${item.description}` : item.description}
          className={cn(itemClass(isActive, isCollapsed), hasSettings && "pl-9")}
        >
          {/* The count grows outwards from the icon corner: it hides no icon and shifts no name. */}
          <span className="relative flex-shrink-0">
            <Icon className="w-5 h-5" strokeWidth={1.5} />
            {badge && (
              <span className="absolute -top-1.5 left-3 min-w-[0.95rem] h-[0.95rem] px-1 flex items-center justify-center rounded-full bg-blue-600 text-white text-[9px] leading-none font-medium ring-2 ring-white dark:ring-gray-900">
                {badge}
              </span>
            )}
          </span>
          {!isCollapsed && <span className="flex-1 min-w-0 truncate">{item.name}</span>}
        </Link>

        {hasSettings && item.onSettingsClick && (
          <button
            onClick={() => { item.onSettingsClick!(); onNavigate?.() }}
            title={`הגדרות ${item.name}`}
            className={settingsClass}
          >
            <SlidersHorizontal className="w-3.5 h-3.5" />
          </button>
        )}

        {hasSettings && !item.onSettingsClick && item.settingsHref && (
          <Link
            to={item.settingsHref}
            onClick={onNavigate}
            title={`הגדרות ${item.name}`}
            className={settingsClass}
          >
            <SlidersHorizontal className="w-3.5 h-3.5" />
          </Link>
        )}
      </div>
    )
  }

  const ThemeIcon = theme === 'dark' ? Sun : Moon
  const themeLabel = theme === 'dark' ? 'מצב בהיר' : 'מצב כהה'

  return (
    <nav className="flex-1 min-h-0 px-3 py-1 space-y-0.5 overflow-y-auto">
      <SectionTitle title="תפריט" isCollapsed={isCollapsed} />
      {navigationItems.filter(item => !item.general).map(renderItem)}

      <SectionTitle title="כללי" isCollapsed={isCollapsed} />
      {navigationItems.filter(item => item.general).map(renderItem)}

      <a
        href="/guide"
        target="_blank"
        rel="noopener noreferrer"
        title="פתח מדריך למשתמש"
        className={itemClass(false, isCollapsed)}
      >
        <BookOpen className="w-5 h-5 flex-shrink-0" strokeWidth={1.5} />
        {!isCollapsed && <span>מדריך למשתמש</span>}
      </a>

      <button
        type="button"
        onClick={toggleTheme}
        title={themeLabel}
        className={itemClass(false, isCollapsed)}
      >
        <ThemeIcon className="w-5 h-5 flex-shrink-0" strokeWidth={1.5} />
        {!isCollapsed && <span>{themeLabel}</span>}
      </button>
    </nav>
  )
}

export function Sidebar({ isCollapsed, onToggle }: SidebarProps) {
  return (
    <motion.aside
      initial={false}
      animate={{ width: isCollapsed ? 80 : 280 }}
      transition={{ duration: 0.3, ease: 'easeInOut' }}
      className="fixed right-0 top-0 h-screen bg-white dark:bg-gray-900 border-l border-gray-200 dark:border-gray-700 flex flex-col z-30"
    >
      {/* Header */}
      <div className="px-4 py-2 border-b border-gray-200 dark:border-gray-700">
        <div className="flex items-center justify-between">
          <Logo size="lg" showText={!isCollapsed} collapsed={isCollapsed} />
          <button
            onClick={onToggle}
            className="p-2 rounded-lg hover:bg-gray-100 dark:hover:bg-gray-800 transition-colors"
          >
            {isCollapsed ? (
              <ChevronLeft className="w-5 h-5 text-gray-600 dark:text-gray-400" />
            ) : (
              <ChevronRight className="w-5 h-5 text-gray-600 dark:text-gray-400" />
            )}
          </button>
        </div>
      </div>

      <SidebarNav isCollapsed={isCollapsed} />
    </motion.aside>
  )
}

interface MobileSidebarProps {
  isOpen: boolean
  onClose: () => void
}

export function MobileSidebar({ isOpen, onClose }: MobileSidebarProps) {
  return (
    <AnimatePresence>
      {isOpen && (
        <>
          {/* Backdrop */}
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className="fixed inset-0 bg-black/50 z-40 lg:hidden"
            onClick={onClose}
          />

          {/* Sidebar */}
          <motion.aside
            initial={{ x: '100%' }}
            animate={{ x: 0 }}
            exit={{ x: '100%' }}
            transition={{ duration: 0.3, ease: 'easeInOut' }}
            className="fixed inset-y-0 right-0 w-80 flex flex-col bg-white dark:bg-gray-900 border-l border-gray-200 dark:border-gray-700 z-50 lg:hidden"
          >
            <div className="px-4 py-2 border-b border-gray-200 dark:border-gray-700">
              <div className="flex items-center justify-between">
                <Logo size="lg" showText={true} />
                <button
                  onClick={onClose}
                  className="p-2 rounded-lg hover:bg-gray-100 dark:hover:bg-gray-800 transition-colors"
                >
                  <X className="w-5 h-5 text-gray-600 dark:text-gray-400" />
                </button>
              </div>
            </div>

            <SidebarNav isMobile onNavigate={onClose} />
          </motion.aside>
        </>
      )}
    </AnimatePresence>
  )
}
