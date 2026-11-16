import type { Metadata } from 'next';
import localFont from 'next/font/local';
import './globals.css';
import './styles/base.css';
import './styles/app.css';
import './styles/marketing.css';
import { METADATA_BASE, pageMetadata } from '../lib/site';

const sans = localFont({ src: './fonts/dm-sans-latin.woff2', variable: '--font-sans', weight: '400 700', display: 'swap' });
const mono = localFont({ src: './fonts/jetbrains-mono-latin.woff2', variable: '--font-mono', weight: '400 500', display: 'swap' });

export const metadata: Metadata = {
  ...pageMetadata('/', 'Tally | Handwritten forms to spreadsheets', 'Read handwritten intake forms on your computer, check the values, and download a CSV or Excel file.'),
  metadataBase: new URL(METADATA_BASE),
  icons: {
    icon: [
      { url: '/icon.svg', type: 'image/svg+xml' },
      { url: '/icon-192.png', sizes: '192x192', type: 'image/png' },
      { url: '/icon-512.png', sizes: '512x512', type: 'image/png' },
    ],
    apple: '/apple-touch-icon.png',
  },
};
export default function RootLayout({ children }: { children: React.ReactNode }) {
  return <html lang="en"><body className={`${sans.variable} ${mono.variable}`}>{children}</body></html>;
}
