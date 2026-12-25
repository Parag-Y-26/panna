import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { BookCover } from './BookCover';

describe('BookCover', () => {
  it('debosses the custom companion name onto the cover', () => {
    const html = renderToStaticMarkup(
      <BookCover onOpen={() => undefined} companionName="Tara" />
    );
    expect(html).toContain('Tara');
    expect(html).toContain('Open Tara and enable microphone listening');
  });

  it('defaults to Panna when no companion name is given', () => {
    const html = renderToStaticMarkup(<BookCover onOpen={() => undefined} />);
    expect(html).toContain('Panna');
  });

  it('never renders a <button> element', () => {
    const html = renderToStaticMarkup(<BookCover onOpen={() => undefined} />);
    expect(html.toLowerCase()).not.toContain('<button');
  });
});
