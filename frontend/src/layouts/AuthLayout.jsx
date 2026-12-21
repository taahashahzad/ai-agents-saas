import { BrandMark } from '../components/landing/LandingIcons';
import { Outlet } from 'react-router-dom';

export default function AuthLayout() {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-slate-50 px-4 py-10">
      <div className="mb-6 flex items-center gap-2">
        <span className="text-indigo-600"><BrandMark /></span>
          <span className="text-xl font-semibold tracking-tight text-slate-900">Agentify</span>
      </div>
      <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-6 sm:p-8">
        <Outlet />
      </div>
    </div>
  );
}
