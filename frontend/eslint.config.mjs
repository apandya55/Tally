import next from 'eslint-config-next/core-web-vitals';

const config = [
  { ignores: ['.next/**', 'out/**', 'public/**', 'node_modules/**', 'next-env.d.ts'] },
  ...next,
  // Pages are exported as static HTML and served by FastAPI, so plain links are intended.
  { rules: { '@next/next/no-html-link-for-pages': 'off' } },
];

export default config;
