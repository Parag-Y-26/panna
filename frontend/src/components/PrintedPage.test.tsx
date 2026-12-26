import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { PrintedPage } from './PrintedPage';
import type { TranscriptLine, WordNote } from '../types/panna';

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

  it('highlights the defined word in its line and shows a sticky note with the meaning', () => {
    const note: WordNote = {
      word: 'lantern',
      meaning: 'लालटेन एक छोटा दीपक है।',
      language: 'hi-IN',
      sentenceId: 'l1',
      lineId: 'l1',
    };
    const lines: TranscriptLine[] = [
      { id: 'l1', text: 'Ravi held a small lantern in the fog.', pauseMs: 0, timestamp: 't', status: 'story' },
      ...LINES.slice(1),
    ];
    const html = renderToStaticMarkup(
      <PrintedPage
        finalLines={lines}
        partialText=""
        dotState="listening"
        explanationLanguage="hi-IN"
        connectionNotice={null}
        evidenceLineId={null}
        wordNote={note}
        onWake={() => undefined}
      />
    );
    expect(html).toContain('printed-page__word--highlighted');
    expect(html).toMatch(/printed-page__word--highlighted[^>]*>lantern</);
    expect(html).toContain('printed-page__sticky-note');
    expect(html).toContain('printed-page__sticky-word');
    expect(html).toContain('printed-page__sticky-meaning');
    expect(html).toContain('लालटेन एक छोटा दीपक है।');
    expect(html).toContain('lang="hi-IN"');
    expect(html.toLowerCase()).not.toContain('<button');
  });

  it('renders no sticky note when no word has been defined', () => {
    const html = render('l1');
    expect(html).not.toContain('printed-page__sticky-note');
    expect(html).not.toContain('printed-page__word--highlighted');
  });
});
