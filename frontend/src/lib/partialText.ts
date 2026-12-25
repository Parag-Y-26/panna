/**
 * Split a live interim transcript into a stable prefix and a newly revised suffix.
 *
 * Uses word-aligned common prefix matching so the stabilized part never re-animates
 * and only the trailing revised span fades in. Splits on whitespace only — never
 * mid-codepoint — so Indic graphemes and ligatures stay intact.
 */
export interface PartialSplit {
  stable: string;
  fresh: string;
}

export function splitPartialText(previous: string, current: string): PartialSplit {
  const prev = previous.trim();
  const curr = current.trim();
  if (!curr) {
    return { stable: '', fresh: '' };
  }
  if (!prev) {
    return { stable: '', fresh: curr };
  }

  const prevWords = prev.split(/\s+/);
  const currWords = curr.split(/\s+/);

  // Find the longest run of identical leading words.
  let commonWords = 0;
  const limit = Math.min(prevWords.length, currWords.length);
  while (commonWords < limit && prevWords[commonWords] === currWords[commonWords]) {
    commonWords += 1;
  }

  // If the previous text was a prefix of the current word sequence (still growing),
  // keep all matched words stable. If the last matched word is the final word of
  // `current` and there are no more words, it's fully stable.
  if (commonWords === 0) {
    return { stable: '', fresh: curr };
  }

  const stable = currWords.slice(0, commonWords).join(' ');
  const fresh = currWords.slice(commonWords).join(' ');
  return { stable, fresh };
}
