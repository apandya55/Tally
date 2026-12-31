import type { ReactNode } from 'react';
import { SiteFooter } from './MarketingSite';
import { SiteHeader } from './SiteHeader';
import { Button } from './ui/button';

type Section = {
  id: string;
  title: string;
  content: ReactNode;
};

export function GuidePage({ title, intro, sections, next }: {
  title: string;
  intro: string;
  sections: Section[];
  next: { href: string; label: string };
}) {
  return (
    <>
      <SiteHeader />
      <main className="app-main guide" id="main" tabIndex={-1}>
        <header className="guide-intro">
          <h1 className="display-title">{title}</h1>
          <p className="lede">{intro}</p>
        </header>
        <div className="guide-layout">
          <nav className="guide-contents" aria-label="On this page">
            <p>On this page</p>
            <ul>{sections.map(({ id, title }) => <li key={id}><a href={`#${id}`}>{title}</a></li>)}</ul>
          </nav>
          <div className="guide-body">
            {sections.map(({ id, title, content }) => (
              <section key={id} aria-labelledby={id}>
                <h2 id={id} tabIndex={-1}>{title}</h2>
                {content}
              </section>
            ))}
            <Button variant="outline" asChild><a href={next.href}>{next.label}</a></Button>
          </div>
        </div>
      </main>
      <SiteFooter />
    </>
  );
}
