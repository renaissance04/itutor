import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { Navigate, Route, Routes } from 'react-router-dom'
import { PageLoader } from '@/components/ui'
import { AppLayout } from '@/layouts/AppLayout'
import ApiSettings from '@/pages/ApiSettings'
import CourseDetail from '@/pages/CourseDetail'
import Courses from '@/pages/Courses'
import Dashboard from '@/pages/Dashboard'
import KnowledgeBase from '@/pages/KnowledgeBase'
import Login from '@/pages/Login'
import Profile from '@/pages/Profile'
import ReportDetail from '@/pages/ReportDetail'
import Reports from '@/pages/Reports'
import Workbench from '@/pages/Workbench'
import { useAuthStore } from '@/stores/auth'

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      refetchOnWindowFocus: false,
      staleTime: 10_000,
    },
  },
})

function RequireAuth({ children }: { children: React.ReactNode }) {
  const { token, user } = useAuthStore()
  if (!token || !user) return <Navigate to="/login" replace />
  return <>{children}</>
}

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route
          element={
            <RequireAuth>
              <AppLayout />
            </RequireAuth>
          }
        >
          <Route path="/" element={<Dashboard />} />
          <Route path="/courses" element={<Courses />} />
          <Route path="/courses/:courseId" element={<CourseDetail />} />
          <Route path="/tutor" element={<Workbench />} />
          <Route path="/knowledge-base" element={<KnowledgeBase />} />
          <Route path="/reports" element={<Reports />} />
          <Route path="/reports/:reportId" element={<ReportDetail />} />
          <Route path="/profile" element={<Profile />} />
          <Route path="/settings/api" element={<ApiSettings />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </QueryClientProvider>
  )
}

export { PageLoader }
