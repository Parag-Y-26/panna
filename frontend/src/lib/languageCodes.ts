import type { ExplanationLanguage } from '../types/panna';

/**
 * Panna's internal canonical Odia code is `od-IN` (used by TTS, Prism, and Translate).
 * HTML `lang` attributes and `Intl` APIs expect the ISO 639-1 code `or-IN`.
 */
export function toHtmlLang(language: ExplanationLanguage | string): string {
  return language === 'od-IN' ? 'or-IN' : language;
}
