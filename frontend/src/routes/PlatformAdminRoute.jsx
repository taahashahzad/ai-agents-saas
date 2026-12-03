import { Outlet } from 'react-router-dom';
import AccessDenied from '../components/AccessDenied';
import { useAuth } from '../hooks/useAuth';

export default function PlatformAdminRoute() {
  const { profile } = useAuth();

  if (profile?.platform_role !== 'system_admin') {
    return (
      <main className="px-4 py-12">
        <AccessDenied message="A platform System Admin account is required." />
      </main>
    );
  }
  return <Outlet />;
}
