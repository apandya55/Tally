import type { Metadata } from 'next';

export const APP_VERSION = '0.5.0';
export const REPOSITORY_URL = 'https://github.com/apandya55/Tally';
export const LOCAL_WORKSPACE_URL = 'http://localhost:8000/app';
export const LOCAL_SETUP_COMMANDS = [
  `git clone ${REPOSITORY_URL}.git`,
  'cd Tally/frontend',
  'npm ci',
  'npm run build',
  'cd ..',
  './dev.sh',
].join('\n');
// Root-relative routes and assets (/app, /demo, /og.png) assume domain-root hosting.
// Set NEXT_PUBLIC_SITE_URL at build time, or let Vercel's build env populate it.
const VERCEL_ORIGIN = process.env.VERCEL_PROJECT_PRODUCTION_URL || process.env.VERCEL_URL;
export const SITE_URL = (
  process.env.NEXT_PUBLIC_SITE_URL || (VERCEL_ORIGIN ? `https://${VERCEL_ORIGIN}` : '')
).replace(/\/+$/, '');
export const METADATA_BASE = SITE_URL || 'http://localhost:8000';
export const CONTACT_URL = `${REPOSITORY_URL}/issues`;
// The double-click download, attached to the matching GitHub release.
export const DOWNLOAD_URL = (
  process.env.NEXT_PUBLIC_DOWNLOAD_URL || `${REPOSITORY_URL}/releases/download/v${APP_VERSION}/Tally-${APP_VERSION}.zip`
).trim();
export const BENCHMARK_URL = `${REPOSITORY_URL}/blob/main/docs/BENCHMARK.md`;
export const PILOT_EMAIL = 'arnav@arnavpandya.com';
export const PILOT_CONTACT_URL = `mailto:${PILOT_EMAIL}?subject=${encodeURIComponent('Free 15-minute Tally setup')}&body=${encodeURIComponent('Organization:\nWhat kind of form you retype:\nAbout how many a week:\nMac or Windows:\nGood times for a call:\n\nPlease don’t attach forms with real people’s information.')}`;
export const OG_IMAGE_URL = SITE_URL ? siteUrl('/og.png') : '/og.png';

export function siteUrl(path = '/') {
  const relativePath = path === '/' ? './' : path.replace(/^\//, '');
  return new URL(relativePath, `${METADATA_BASE}/`).toString();
}

export function pageMetadata(path: string, title: string, description: string): Metadata {
  const url = SITE_URL ? siteUrl(path) : undefined;
  return {
    title,
    description,
    ...(url ? { alternates: { canonical: url } } : {}),
    openGraph: {
      title,
      description,
      type: 'website',
      ...(url ? { url } : {}),
      siteName: 'Tally',
      images: [{ url: OG_IMAGE_URL, width: 1200, height: 630, alt: 'Tally’s quick check showing extracted values beside handwritten pantry form fields.' }],
    },
    twitter: {
      card: 'summary_large_image',
      title,
      description,
      images: [OG_IMAGE_URL],
    },
  };
}
