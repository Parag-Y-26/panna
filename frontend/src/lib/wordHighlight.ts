import type { TranscriptLine } from '../types/panna';
import { segmentLineByNames } from './nameUnderline';

export interface WordSegment {
  text: string;
  isName: boolean;
  isWord: boolean;
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function wordPattern(word: string): RegExp | null {
  const needle = word.trim();
  if (!needle) {
    return null;
  }
  return new RegExp(
    `(?<![\\p{L}\\p{M}\\p{N}_])(${escapeRegExp(needle)})(?![\\p{L}\\p{M}\\p{N}_])`,
    'giu'
  );
}

/**
 * Split a line into plain, character-name, and highlighted-word segments.
 * The word match is Unicode-aware and case-insensitive so Indic ligatures stay intact.
 */
export function segmentLineForWord(
  text: string,
  names: string[],
  word: string | null
): WordSegment[] {
  const pattern = word ? wordPattern(word) : null;
  if (!pattern || !text) {
    return segmentLineByNames(text, names).map((segment) => ({ ...segment, isWord: false }));
  }
  const segments: WordSegment[] = [];
  for (const base of segmentLineByNames(text, names)) {
    if (base.isName) {
      // A highlighted word may itself be a character name; still split it for the wash.
      let lastIndex = 0;
      let match: RegExpExecArray | null;
      pattern.lastIndex = 0;
      while ((match = pattern.exec(base.text)) !== null) {
        if (match.index > lastIndex) {
          segments.push({ text: base.text.slice(lastIndex, match.index), isName: true, isWord: false });
        }
        segments.push({ text: match[0], isName: true, isWord: true });
        lastIndex = match.index + match[0].length;
      }
      if (lastIndex < base.text.length) {
        segments.push({ text: base.text.slice(lastIndex), isName: true, isWord: false });
      }
      continue;
    }
    let lastIndex = 0;
    let match: RegExpExecArray | null;
    pattern.lastIndex = 0;
    while ((match = pattern.exec(base.text)) !== null) {
      if (match.index > lastIndex) {
        segments.push({ text: base.text.slice(lastIndex, match.index), isName: false, isWord: false });
      }
      segments.push({ text: match[0], isName: false, isWord: true });
      lastIndex = match.index + match[0].length;
    }
    if (lastIndex < base.text.length) {
      segments.push({ text: base.text.slice(lastIndex), isName: false, isWord: false });
    }
  }
  return segments.length > 0 ? segments : [{ text, isName: false, isWord: false }];
}

/**
 * Pick the line that contains the highlighted word, preferring the backend's sentence id.
 */
export function findWordLineId(
  lines: TranscriptLine[],
  word: string,
  sentenceId: string | null
): string | null {
  if (sentenceId) {
    const byId = lines.find((line) => line.id === sentenceId);
    if (byId) {
      return byId.id;
    }
  }
  const pattern = wordPattern(word);
  if (!pattern) {
    return null;
  }
  for (let idx = lines.length - 1; idx >= 0; idx -= 1) {
    pattern.lastIndex = 0;
    if (pattern.test(lines[idx].text)) {
      return lines[idx].id;
    }
  }
  return null;
}
