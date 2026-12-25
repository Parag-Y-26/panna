import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { FlyleafSetup } from './FlyleafSetup';

function render() {
  return renderToStaticMarkup(
    <FlyleafSetup initialCompanionName="Panna" onConfigured={() => undefined} />
  );
}

describe('FlyleafSetup', () => {
  it('renders the Ex Libris flyleaf with two borderless inputs and no <button>', () => {
    const html = render();
    expect(html).toContain('flyleaf__column');
    expect(html).toContain('Ex Libris');
    expect(html).toContain('What would you like to call this book?');
    expect(html).toContain('Your Sarvam API key');
    expect(html).toContain('type="password"');
    expect(html).toContain('autoComplete="off"');
    expect(html.toLowerCase()).toContain('spellcheck="false"');
    expect(html.toLowerCase()).not.toContain('<button');
  });

  it('links to the Sarvam Dashboard safely', () => {
    const html = render();
    expect(html).toContain('https://dashboard.sarvam.ai');
    expect(html).toContain('target="_blank"');
    expect(html).toContain('rel="noopener noreferrer"');
  });

  it('renders the colophon cue as role=button with tabIndex', () => {
    const html = render();
    expect(html).toContain('Turn the page');
    expect(html).toContain('role="button"');
    expect(html.toLowerCase()).toContain('tabindex="0"');
  });
});
