import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { PrintedPage } from './PrintedPage';
import type { TranscriptLine } from '../types/panna';

const LINES: TranscriptLine[] = [
  { id: 'l1', text: 'Ravi found a brass key.', pauseMs: 0, timestamp: 't', status: 'story' },
  { id: 'l2', text: 'Meera waited by the bridge.', pauseMs: 0, timestamp: 't', status: 'story' },
];

function render(evidenceLineId: string | null, language: 'hi-IN' | 'en-IN' = 'en-IN') {
  return renderToStaticMarkup(
    <PrintedPage
      finalLines={LINES}
      partialText=""
      dotState="listening"
      explanationLanguage={language}
      connectionNotice={null}
      evidenceLineId={evidenceLineId}
      onWake={() => undefined}
    />
  );
}

describe('PrintedPage', () => {
  it('applies the vermilion evidence wash to the matching line only', () => {
    const html = render('l2');
    const matches = html.match(/printed-page__final--evidence/g) ?? [];
    expect(matches).toHaveLength(1);
    // The washed span wraps the evidence sentence text (possibly inside a nested name span).
    expect(html).toMatch(/printed-page__final--evidence[^>]*>[\s\S]*?Meera waited by the bridge\./);
  });

  it('renders no evidence wash when no line is highlighted', () => {
    const html = render(null);
    expect(html).not.toContain('printed-page__final--evidence');
  });

  it('localizes the preface examples to the chosen language', () => {
    const hindi = renderToStaticMarkup(
      <PrintedPage
        finalLines={[]}
        partialText=""
        dotState="listening"
        explanationLanguage="hi-IN"
        connectionNotice={null}
        evidenceLineId={null}
        onWake={() => undefined}
      />
    );
    expect(hindi).toContain('अरे, अभी क्या हुआ?');
    expect(hindi).not.toContain('Wait, what just happened?');
  });

  it('never renders a <button> element', () => {
    expect(render('l1').toLowerCase()).not.toContain('<button');
  });
});
