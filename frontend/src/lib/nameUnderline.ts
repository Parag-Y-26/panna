import type { StoryGraph } from '../types/panna';

export interface TextSegment {
  text: string;
  isName: boolean;
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/**
 * Collect canonical character names (with locked overrides applied) for underlining.
 * Longest-first so multi-word names win over their prefixes.
 */
export function collectCanonicalNames(
  graph: StoryGraph,
  lockedOverrides: Record<string, string> = {}
): string[] {
  const names = new Set<string>();
  for (const char of graph.characters) {
    const name = char.canonical_name.trim();
    if (name) {
      names.add(name);
    }
  }
  for (const value of Object.values(lockedOverrides)) {
    const name = value.trim();
    if (name) {
      names.add(name);
    }
  }
  return Array.from(names).sort((a, b) => b.length - a.length);
}

/**
 * Split a line into plain and canonical-name segments for subtle dotted-vermilion underlining.
 * Uses Unicode-aware word boundaries so Indic script ligatures are never split mid-grapheme.
 */
export function segmentLineByNames(text: string, names: string[]): TextSegment[] {
  const usable = names.map((n) => n.trim()).filter(Boolean);
  if (usable.length === 0 || !text) {
    return [{ text, isName: false }];
  }
  const pattern = new RegExp(
    `(?<![\\p{L}\\p{M}\\p{N}_])(${usable.map(escapeRegExp).join('|')})(?![\\p{L}\\p{M}\\p{N}_])`,
    'gu'
  );
  const segments: TextSegment[] = [];
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  while ((match = pattern.exec(text)) !== null) {
    if (match.index > lastIndex) {
      segments.push({ text: text.slice(lastIndex, match.index), isName: false });
    }
    segments.push({ text: match[0], isName: true });
    lastIndex = match.index + match[0].length;
  }
  if (lastIndex < text.length) {
    segments.push({ text: text.slice(lastIndex), isName: false });
  }
  return segments.length > 0 ? segments : [{ text, isName: false }];
}
