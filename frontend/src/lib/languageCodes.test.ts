import { describe, expect, it } from 'vitest';
import { toHtmlLang } from './languageCodes';

describe('toHtmlLang', () => {
  it('maps Panna canonical od-IN to HTML or-IN', () => {
    expect(toHtmlLang('od-IN')).toBe('or-IN');
  });

  it('leaves all other language codes unchanged', () => {
    expect(toHtmlLang('hi-IN')).toBe('hi-IN');
    expect(toHtmlLang('ta-IN')).toBe('ta-IN');
    expect(toHtmlLang('en-IN')).toBe('en-IN');
  });
});
