import { lazy, Suspense } from 'react';
import { Route, Routes } from 'react-router-dom';
import Spinner from './components/Spinner';
import { useAuth } from './hooks/useAuth';
import ProtectedRoute from './routes/ProtectedRoute';
import PlatformAdminRoute from './routes/PlatformAdminRoute';
import PublicOnlyRoute from './routes/PublicOnlyRoute';
import AuthLayout from './layouts/AuthLayout';
import DashboardLayout from './layouts/DashboardLayout';
import LoginPage from './pages/LoginPage';
import RegisterPage from './pages/RegisterPage';
import DashboardPage from './pages/DashboardPage';
import CreateBusinessPage from './pages/CreateBusinessPage';
import BusinessDetailsPage from './pages/BusinessDetailsPage';
import KnowledgeBasePage from './pages/KnowledgeBasePage';
import TeamPage from './pages/TeamPage';
import InvitationsPage from './pages/InvitationsPage';
import BillingPage from './pages/BillingPage';
import ProfilePage from './pages/ProfilePage';
import NotFoundPage from './pages/NotFoundPage';
import AgentManagementPage from './pages/AgentManagementPage';
import WhatsAppPage from './pages/WhatsAppPage';
import AgentRequestsPage from './pages/AgentRequestsPage';
import BusinessOperationsPage from './pages/BusinessOperationsPage';
import WebsiteDeploymentsPage from './pages/WebsiteDeploymentsPage';

const LandingPage = lazy(() => import('./pages/LandingPage'));
const AdminLayout = lazy(() => import('./pages/admin/AdminLayout'));
const AdminOverview = lazy(() => import('./pages/admin/AdminOverview'));
const AdminBusinesses = lazy(() => import('./pages/admin/AdminBusinesses').then((module) => ({ default: module.AdminBusinesses })));
const AdminBusinessDetail = lazy(() => import('./pages/admin/AdminBusinesses').then((module) => ({ default: module.AdminBusinessDetail })));
const AdminRequests = lazy(() => import('./pages/admin/AdminRequests').then((module) => ({ default: module.AdminRequests })));
const AdminRequestDetail = lazy(() => import('./pages/admin/AdminRequests').then((module) => ({ default: module.AdminRequestDetail })));
const AdminAgents = lazy(() => import('./pages/admin/AdminAnalytics').then((module) => ({ default: module.AdminAgents })));
const AdminAgentDetail = lazy(() => import('./pages/admin/AdminAnalytics').then((module) => ({ default: module.AdminAgentDetail })));
const AdminRag = lazy(() => import('./pages/admin/AdminAnalytics').then((module) => ({ default: module.AdminRag })));
const AdminUsage = lazy(() => import('./pages/admin/AdminAnalytics').then((module) => ({ default: module.AdminUsage })));
const AdminPerformance = lazy(() => import('./pages/admin/AdminOperations').then((module) => ({ default: module.AdminPerformance })));
const AdminErrors = lazy(() => import('./pages/admin/AdminOperations').then((module) => ({ default: module.AdminErrors })));
const AdminSettings = lazy(() => import('./pages/admin/AdminOperations').then((module) => ({ default: module.AdminSettings })));

export default function App() {
  const { user, loading } = useAuth();
  const showLanding = !loading && !user;

  return (
    <Routes>
      {showLanding && (
        <Route path="/" element={(
          <Suspense fallback={<Spinner fullScreen label="Loading..." />}>
            <LandingPage />
          </Suspense>
        )} />
      )}
      <Route element={<PublicOnlyRoute />}>
        <Route element={<AuthLayout />}>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/register" element={<RegisterPage />} />
        </Route>
      </Route>

      <Route element={<ProtectedRoute />}>
        <Route element={<PlatformAdminRoute />}>
          <Route path="/admin" element={
            <Suspense fallback={<Spinner fullScreen label="Loading platform administration..." />}>
              <AdminLayout />
            </Suspense>
          }>
            <Route index element={<AdminOverview />} />
            <Route path="businesses" element={<AdminBusinesses />} />
            <Route path="businesses/:businessId" element={<AdminBusinessDetail />} />
            <Route path="requests" element={<AdminRequests />} />
            <Route path="requests/:requestId" element={<AdminRequestDetail />} />
            <Route path="agents" element={<AdminAgents />} />
            <Route path="agents/:agentId" element={<AdminAgentDetail />} />
            <Route path="rag" element={<AdminRag />} />
            <Route path="usage" element={<AdminUsage />} />
            <Route path="performance" element={<AdminPerformance />} />
            <Route path="errors" element={<AdminErrors />} />
            <Route path="settings" element={<AdminSettings />} />
          </Route>
        </Route>
        <Route element={<DashboardLayout />}>
          {!showLanding && <Route path="/" element={<DashboardPage />} />}
          <Route path="/businesses/new" element={<CreateBusinessPage />} />
          <Route path="/businesses/:id" element={<BusinessDetailsPage />} />
          <Route path="/knowledge" element={<KnowledgeBasePage />} />
          <Route path="/agents" element={<AgentManagementPage />} />
          <Route path="/website-deployments" element={<WebsiteDeploymentsPage />} />
          <Route path="/whatsapp" element={<WhatsAppPage />} />
          <Route path="/business-operations" element={<BusinessOperationsPage />} />
          <Route path="/agent-requests" element={<AgentRequestsPage />} />
          <Route path="/team" element={<TeamPage />} />
          <Route path="/invitations" element={<InvitationsPage />} />
          <Route path="/billing" element={<BillingPage />} />
          <Route path="/profile" element={<ProfilePage />} />
        </Route>
      </Route>

      <Route path="*" element={<NotFoundPage />} />
    </Routes>
  );
}
