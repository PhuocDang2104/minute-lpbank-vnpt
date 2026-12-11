import { useEffect, useMemo, useState } from 'react'
import { NavLink, useLocation, useNavigate } from 'react-router-dom'
import {
  Plus,
  Home,
  BookOpen,
  LayoutGrid,
  Settings,
  Info,
  FolderPlus,
  Calendar,
  LogOut,
  X,
} from 'lucide-react'
import { currentUser } from '../../store/mockData'
import { getStoredUser, logout } from '../../lib/api/auth'
import { Modal } from '../../components/ui/Modal'
import { CreateMeetingForm } from '../../features/meetings/components/CreateMeetingForm'
import { projectsApi } from '../../lib/api/projects'
import { usersApi } from '../../lib/api/users'
import { USE_API } from '../../config/env'
import { useLocaleText } from '../../i18n/useLocaleText'

interface NavItem {
  path: string
  label: string
  icon: React.ReactNode
  isActive?: (pathname: string) => boolean
}

interface SidebarProps {
  isMobileOpen: boolean
  onRequestClose: () => void
}

const readRoleFromPersonalizationStorage = (userId: string): string => {
  if (!userId || typeof window === 'undefined') return ''
  try {
    const raw = localStorage.getItem(`minute_settings_${userId}`)
    if (!raw) return ''
    const parsed = JSON.parse(raw) as {
      personalization?: {
        role?: string | null
      }
    }
    return String(parsed.personalization?.role || '').trim()
  } catch {
    return ''
  }
}

const Sidebar = ({ isMobileOpen, onRequestClose }: SidebarProps) => {
  const location = useLocation()
  const navigate = useNavigate()
  const storedUser = getStoredUser()
  const displayUser = storedUser || currentUser
  const { lt } = useLocaleText()
  const activeUserId = String(displayUser.id || '').trim()
  const userName =
    ('display_name' in displayUser ? displayUser.display_name : undefined) ||
    ('displayName' in displayUser ? displayUser.displayName : undefined) ||
    'Minute User'
  const [personalRole, setPersonalRole] = useState(() => readRoleFromPersonalizationStorage(activeUserId))
  const accountRoleLabel = useMemo(() => {
    const normalized = String(displayUser.role || '').trim().toLowerCase()
    if (normalized === 'admin') return 'Admin'
    if (normalized === 'pmo') return 'PMO'
    if (normalized === 'chair') return lt('Chủ trì', 'Chair')
    return lt('Thành viên', 'Member')
  }, [displayUser.role, lt])
  const userRole = personalRole.trim() || accountRoleLabel

  const [isCreateMenuOpen, setIsCreateMenuOpen] = useState(false)
  const [isMeetingModalOpen, setIsMeetingModalOpen] = useState(false)
  const [isProjectModalOpen, setIsProjectModalOpen] = useState(false)
  const [isCreatingProject, setIsCreatingProject] = useState(false)
  const [projectError, setProjectError] = useState<string | null>(null)
  const [createProjectForm, setCreateProjectForm] = useState({
    name: '',
    code: '',
    description: '',
    objective: '',
  })

  useEffect(() => {
    setPersonalRole(readRoleFromPersonalizationStorage(activeUserId))
  }, [activeUserId, location.pathname])

  useEffect(() => {
    if (!activeUserId) return
    let isActive = true

    const loadRoleFromServer = async () => {
      try {
        const response = await usersApi.getLlmSettings(activeUserId)
        if (!isActive) return
        const role = String(response.behavior?.role || '').trim()
        if (!role) return
        setPersonalRole(role)
      } catch {
        // Keep local/account fallback when LLM behavior cannot be loaded.
      }
    }

    void loadRoleFromServer()
    return () => {
      isActive = false
    }
  }, [activeUserId])

  const handleCreateSuccess = (meetingId?: string) => {
    setIsMeetingModalOpen(false)
    if (meetingId) {
      navigate(`/app/meetings/${meetingId}/detail`)
    }
  }

  const handleLogout = () => {
    onRequestClose()
    void logout()
      .catch(() => null)
      .finally(() => navigate('/'))
  }

  const openNewProject = () => {
    setIsCreateMenuOpen(false)
    setProjectError(null)
    setIsProjectModalOpen(true)
  }

  const openNewSession = () => {
    setIsCreateMenuOpen(false)
    setIsMeetingModalOpen(true)
  }

  const handleCreateProject = async () => {
    if (!createProjectForm.name.trim()) return
    setIsCreatingProject(true)
    setProjectError(null)

    try {
      if (!USE_API) {
        setIsProjectModalOpen(false)
        setCreateProjectForm({ name: '', code: '', description: '', objective: '' })
        return
      }

      const created = await projectsApi.create({
        name: createProjectForm.name.trim(),
        code: createProjectForm.code.trim() || undefined,
        description: createProjectForm.description.trim() || undefined,
        objective: createProjectForm.objective.trim() || undefined,
      })
      setIsProjectModalOpen(false)
      setCreateProjectForm({ name: '', code: '', description: '', objective: '' })
      navigate(`/app/projects/${created.id}`)
    } catch (err) {
      console.error('Create project failed:', err)
      setProjectError(lt('Không thể tạo dự án. Vui lòng thử lại.', 'Unable to create project. Please try again.'))
    } finally {
      setIsCreatingProject(false)
    }
  }

  const navItems: NavItem[] = [
    {
      path: '/app/home',
      label: lt('Home', 'Home'),
      icon: <Home size={18} />,
      isActive: (pathname: string) => pathname === '/app' || pathname === '/app/home' || pathname === '/app/dashboard',
    },
    { path: '/app/meetings', label: lt('Workspace', 'Workspace'), icon: <LayoutGrid size={18} />,
      isActive: path => path.startsWith('/app/meetings') && !path.endsWith('/study') },
    { path: '/app/study', label: lt('Học tập', 'Learning'), icon: <BookOpen size={18} />,
      isActive: path => path === '/app/study' || /^\/app\/meetings\/[^/]+\/study$/.test(path) },
  ]

  const bottomNavItems: NavItem[] = [
    { path: '/app/settings', label: lt('Cài đặt', 'Settings'), icon: <Settings size={18} /> },
    { path: '/about', label: lt('About', 'About'), icon: <Info size={18} /> },
  ]

  return (
    <aside
      id="app-sidebar"
      className={`sidebar app-shell__sidebar ${isMobileOpen ? 'sidebar--mobile-open' : ''}`}
    >
      {/* Logo */}
      <div className="sidebar__header">
        <div className="sidebar__header-top">
          <div className="sidebar__logo">
            <div className="sidebar__logo-icon" style={{ padding: 0, background: 'transparent' }}>
              <img
                src="/minute_icon.svg"
                alt="Minute"
                style={{ width: 34, height: 34, objectFit: 'contain' }}
              />
            </div>
            <span className="sidebar__logo-text">Minute</span>
          </div>
          <button
            type="button"
            className="sidebar__close-btn"
            onClick={onRequestClose}
            aria-label="Close navigation menu"
          >
            <X size={16} />
          </button>
        </div>
      </div>

      {/* Navigation */}
      <nav className="sidebar__nav">
        <div className="sidebar__nav-section">
          <ul className="sidebar__nav-list">
            <li className="sidebar__nav-item sidebar__nav-item--create">
              <button
                onClick={() => {
                  onRequestClose()
                  setIsCreateMenuOpen(true)
                }}
                className="sidebar__nav-link sidebar__nav-link--action sidebar__nav-link--create"
                type="button"
              >
                <span className="sidebar__nav-icon">
                  <Plus size={18} />
                </span>
                <span className="sidebar__nav-label">
                  {lt('Tạo mới', 'Create')}
                </span>
              </button>
            </li>
            {navItems.map((item) => (
              <li key={item.path} className="sidebar__nav-item">
                <NavLink
                  to={item.path}
                  onClick={onRequestClose}
                  className={({ isActive }) => {
                    const active = item.isActive
                      ? item.isActive(location.pathname)
                      : isActive || location.pathname.startsWith(`${item.path}/`)
                    return `sidebar__nav-link ${active ? 'active' : ''}`
                  }}
                >
                  <span className="sidebar__nav-icon">{item.icon}</span>
                  <span className="sidebar__nav-label">{item.label}</span>
                </NavLink>
              </li>
            ))}
          </ul>
        </div>

        <div style={{ flex: 1 }} />

        <div className="sidebar__nav-section">
          <ul className="sidebar__nav-list">
            {bottomNavItems.map((item) => (
              <li key={item.path} className="sidebar__nav-item">
                <NavLink
                  to={item.path}
                  onClick={onRequestClose}
                  className={({ isActive }) =>
                    `sidebar__nav-link ${isActive ? 'active' : ''}`
                  }
                >
                  <span className="sidebar__nav-icon">{item.icon}</span>
                  <span className="sidebar__nav-label">{item.label}</span>
                </NavLink>
              </li>
            ))}
            <li className="sidebar__nav-item sidebar__nav-item--mobile-only">
              <button
                type="button"
                className="sidebar__nav-link"
                onClick={handleLogout}
              >
                <span className="sidebar__nav-icon">
                  <LogOut size={18} />
                </span>
                <span className="sidebar__nav-label">{lt('Dang xuat', 'Logout')}</span>
              </button>
            </li>
          </ul>
        </div>
      </nav>

      {/* User Profile */}
      <div className="sidebar__footer">
        <div className="sidebar__user">
          <div className="sidebar__avatar">
            <img
              className="sidebar__avatar-image"
              src="/asset/gemini-ava.png"
              alt="Gemini avatar"
            />
          </div>
          <div className="sidebar__user-info">
            <div className="sidebar__user-name">{userName}</div>
            <div className="sidebar__user-role">{userRole}</div>
          </div>
        </div>
      </div>

      {/* Create Menu */}
      <Modal
        isOpen={isCreateMenuOpen}
        onClose={() => setIsCreateMenuOpen(false)}
        title={lt('Tạo mới', 'Create')}
        size="sm"
      >
        <div className="create-menu">
          <button className="create-menu__item" onClick={openNewProject}>
            <div className="create-menu__icon">
              <FolderPlus size={18} />
            </div>
            <div className="create-menu__content">
              <div className="create-menu__title">{lt('Dự án mới', 'New project')}</div>
              <div className="create-menu__desc">{lt('Tạo folder dự án mới', 'Create a new project workspace')}</div>
            </div>
          </button>
          <button className="create-menu__item" onClick={openNewSession}>
            <div className="create-menu__icon create-menu__icon--alt">
              <Calendar size={18} />
            </div>
            <div className="create-menu__content">
              <div className="create-menu__title">{lt('Phiên mới', 'New session')}</div>
              <div className="create-menu__desc">{lt('Tạo phiên làm việc mới', 'Create a new working session')}</div>
            </div>
          </button>
        </div>
      </Modal>

      {/* Create Meeting Modal */}
      <Modal
        isOpen={isMeetingModalOpen}
        onClose={() => setIsMeetingModalOpen(false)}
        title={lt('Tạo phiên làm việc mới', 'Create new working session')}
        size="lg"
      >
        <CreateMeetingForm
          onSuccess={handleCreateSuccess}
          onCancel={() => setIsMeetingModalOpen(false)}
        />
      </Modal>

      {/* Create Project Modal */}
      <Modal
        isOpen={isProjectModalOpen}
        onClose={() => setIsProjectModalOpen(false)}
        title={lt('Tạo dự án mới', 'Create new project')}
        size="lg"
      >
        <div className="project-modal">
          {projectError && (
            <div className="form-error">
              {projectError}
            </div>
          )}
          <div className="project-modal__grid">
            <label>
              <span>{lt('Tên dự án *', 'Project name *')}</span>
              <input
                className="form-input"
                value={createProjectForm.name}
                onChange={(e) => setCreateProjectForm(prev => ({ ...prev, name: e.target.value }))}
                placeholder={lt('VD: Core Banking Modernization', 'e.g. Core Banking Modernization')}
              />
            </label>
            <label>
              <span>{lt('Mã dự án', 'Project code')}</span>
              <input
                className="form-input"
                value={createProjectForm.code}
                onChange={(e) => setCreateProjectForm(prev => ({ ...prev, code: e.target.value }))}
                placeholder="CB-2024"
              />
            </label>
            <label className="project-modal__full">
              <span>{lt('Mô tả', 'Description')}</span>
              <textarea
                className="form-textarea"
                rows={3}
                value={createProjectForm.description}
                onChange={(e) => setCreateProjectForm(prev => ({ ...prev, description: e.target.value }))}
                placeholder={lt('Tóm tắt dự án, phạm vi, stakeholder...', 'Project summary, scope, stakeholders...')}
              />
            </label>
            <label className="project-modal__full">
              <span>{lt('Mục tiêu', 'Objective')}</span>
              <textarea
                className="form-textarea"
                rows={3}
                value={createProjectForm.objective}
                onChange={(e) => setCreateProjectForm(prev => ({ ...prev, objective: e.target.value }))}
                placeholder={lt('Mô tả các OKR, goal chính...', 'Describe key OKRs and goals...')}
              />
            </label>
          </div>
          <div className="project-modal__actions">
            <button className="btn btn--secondary" onClick={() => setIsProjectModalOpen(false)} disabled={isCreatingProject}>
              {lt('Hủy', 'Cancel')}
            </button>
            <button className="btn btn--primary" onClick={handleCreateProject} disabled={!createProjectForm.name.trim() || isCreatingProject}>
              {isCreatingProject ? lt('Đang tạo...', 'Creating...') : lt('Tạo dự án', 'Create project')}
            </button>
          </div>
        </div>
      </Modal>
    </aside>
  )
}

export default Sidebar

