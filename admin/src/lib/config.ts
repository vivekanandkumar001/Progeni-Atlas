/**
 * Centralized Non-Secret Frontend Configuration
 *
 * All runtime parameters have safe, explicit defaults.
 */

export function resolveBackendApiUrl(): string {
  const envUrl = process.env.NEXT_PUBLIC_API_URL?.split(',')[0]?.trim();
  const base =
    envUrl ||
    (process.env.NODE_ENV === 'production'
      ? 'https://api-atlas.progeni.live'
      : 'http://127.0.0.1:5000');
  return base.replace(/\/+$/, '');
}

export const FRONTEND_CONFIG = {
  /** Backend API proxy target (used for Next.js server-side rewrites and direct API calls) */
  apiUrl: resolveBackendApiUrl(),

  /** Remote image allowed hostnames */
  allowedImageHosts: (process.env.ALLOWED_IMAGE_HOSTS || 'res.cloudinary.com,app.progeni.live')
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean),
} as const;

export default FRONTEND_CONFIG;
