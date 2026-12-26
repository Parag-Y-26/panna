import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { PageIndex } from './PageIndex';
import type { PageRecord } from '../types/panna';

const PAGES: PageRecord[] = [
  {
    id: 'p1',
    pageNumber: 1,
    title: 'Ravi found a brass key.',
    lines: [
      { id: 'l1', text: 'Ravi found a brass key.', pauseMs: 0, timestamp: 't', status: 'story' },
    ],
    createdAt: '2026-12-25T10:00:00.000Z',
    updatedAt: '2026-12-25T10:05:00.000Z',
  },
  {
    id: 'p2',
    pageNumber: 2,
    title: '',
    lines: [],
    createdAt: '2026-12-25T10:06:00.000Z',
    updatedAt: '2026-12-25T10:06:00.000Z',
  },
];

function render(pages: PageRecord[] = PAGES, activePageId = 'p1') {
  return renderToStaticMarkup(
    <PageIndex
      pages={pages}
      activePageId={activePageId}
      explanationLanguage="en-IN"
      dotState="listening"
      connectionNotice={null}
      onSelectPage={() => undefined}
      onCreatePage={() => undefined}
      onReturnToActive={() => undefined}
      onWake={() => undefined}
    />
  );
}

describe('PageIndex', () => {
  it('renders each page number, snippet, and blank-page label', () => {
    const html = render();
    expect(html).toContain('Ravi found a brass key.');
    expect(html).toContain('Blank page');
    expect(html).toContain('1 line');
    expect(html).toContain('0 lines');
  });

  it('marks the active page with aria-current', () => {
    const html = render(PAGES, 'p2');
    expect(html).toMatch(/aria-current="page"[^>]*>[\s\S]*?Blank page/);
  });

  it('offers new-page and return-to-active actions without <button>', () => {
    const html = render();
    expect(html).toContain('New page');
    expect(html).toContain('Return to active page');
    expect(html.toLowerCase()).not.toContain('<button');
  });

  it('localizes the index title', () => {
    const html = renderToStaticMarkup(
      <PageIndex
        pages={PAGES}
        activePageId="p1"
        explanationLanguage="hi-IN"
        dotState="listening"
        connectionNotice={null}
        onSelectPage={() => undefined}
        onCreatePage={() => undefined}
        onReturnToActive={() => undefined}
        onWake={() => undefined}
      />
    );
    expect(html).toContain('विषय-सूची');
  });
});
