import { createHashRouter } from 'react-router-dom'
import { lazy } from 'react'
import AppShell from '../layout/AppShell'
import About from '../routes/About'
import Roadmap from '../routes/Roadmap'
import Pricing from '../routes/Pricing'
import MeetingLayout from '../layout/MeetingLayout'
import Landing from '../routes/Landing'
import Login from '../routes/Login'
import Register from '../routes/Register'
import { RequireAuth } from '../../context/AuthContext'

const Dashboard = lazy(() => import('../routes/Dashboard'))
const Calendar = lazy(() => import('../routes/Calendar'))
const Meetings = lazy(() => import('../routes/Meetings'))
const MeetingIn = lazy(() => import('../routes/Meetings/MeetingIn'))
const MeetingPost = lazy(() => import('../routes/Meetings/MeetingPost'))
const MeetingDock = lazy(() => import('../routes/Meetings/MeetingDock'))
const MeetingCapture = lazy(() => import('../routes/Meetings/MeetingCapture'))
const KnowledgeHub = lazy(() => import('../routes/KnowledgeHub'))
const Projects = lazy(() => import('../routes/Projects'))
const ProjectDetail = lazy(() => import('../routes/Projects/ProjectDetail'))
const Tasks = lazy(() => import('../routes/Tasks'))
const Settings = lazy(() => import('../routes/Settings'))
const MeetingDetail = lazy(() => import('../../features/meetings/components/MeetingDetail'))
const AdminConsole = lazy(() => import('../routes/AdminConsole'))
const TemplateManagement = lazy(() => import('../routes/TemplateManagement'))
const StudyHome = lazy(() => import('../routes/Meetings/StudyHome'))
const StudyLesson = lazy(() => import('../routes/Meetings/StudyLesson'))

const router = createHashRouter([
  // Public routes
  { path: '/', element: <Landing /> },
  { path: '/login', element: <Login /> },
  { path: '/register', element: <Register /> },
  { path: '/about', element: <About /> },
  { path: '/roadmap/*', element: <Roadmap /> },
  { path: '/pricing/*', element: <Pricing /> },

  // App routes (with shell) - Auth required
  {
    path: '/app',
    element: (
      <RequireAuth>
        <AppShell />
      </RequireAuth>
    ),
    children: [
      { index: true, element: <Dashboard /> },
      { path: 'home', element: <Dashboard /> },
      { path: 'dashboard', element: <Dashboard /> },
      { path: 'study', element: <StudyHome /> },
      { path: 'meetings/:meetingId/study', element: <StudyLesson /> },
      { path: 'calendar', element: <Calendar /> },
      {
        path: 'meetings',
        element: <Meetings />,
      },
      {
        path: 'projects',
        element: <Projects />,
      },
      {
        path: 'projects/:projectId',
        element: <ProjectDetail />,
      },
      {
        path: 'meetings/:meetingId/detail',
        element: <MeetingDetail />,
      },
      {
        path: 'meetings/:meetingId/dock',
        element: <MeetingDock />,
      },
      {
        path: 'meetings/:meetingId/capture',
        element: <MeetingCapture />,
      },
      {
        path: 'meetings/:meetingId',
        element: <MeetingLayout />,
        children: [
          // Removed pre-meeting - focus on in & post
          { path: 'in', element: <MeetingIn /> },
          { path: 'post', element: <MeetingPost /> },
        ],
      },
      // Removed projects routes
      { path: 'knowledge', element: <KnowledgeHub /> },
      { path: 'tasks', element: <Tasks /> },
      { path: 'settings', element: <Settings /> },
      { path: 'admin', element: <AdminConsole /> },
      { path: 'templates', element: <TemplateManagement /> },
    ],
  },
])

export default router
