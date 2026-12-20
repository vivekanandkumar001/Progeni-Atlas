import Link from 'next/link';
import { redirect } from 'next/navigation';

/**
 * The super-admin console lives in the separate `admin` Next.js app.
 * This stub keeps legacy links working: when NEXT_PUBLIC_ADMIN_APP_URL is
 * configured we redirect there, otherwise we explain where the console went.
 */
const ADMIN_APP_URL = process.env.NEXT_PUBLIC_ADMIN_APP_URL;

export default function SuperAdminRedirectPage() {
  if (ADMIN_APP_URL) redirect(ADMIN_APP_URL);

  return (
    <main className="min-h-screen flex items-center justify-center px-6">
      <div className="max-w-md text-center space-y-4">
        <h1 className="text-2xl font-semibold">Admin console moved</h1>
        <p className="text-sm opacity-80">
          The super-admin console is deployed as a separate app. Set{' '}
          <code className="font-mono">NEXT_PUBLIC_ADMIN_APP_URL</code> to its URL, or open it
          directly.
        </p>
        <Link href="/login?logout" className="inline-block underline text-sm">
          Sign out
        </Link>
      </div>
    </main>
  );
}
