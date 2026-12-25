/**
 * Deterministic text-width estimation with an optional browser canvas measurement.
 * Kept dependency-free so both mapLayout and pretextLayout can share it.
 */

export function estimateTextWidth(text: string, fontSize: number): number {
  let units = 0;
  for (const ch of text) {
    if (/\p{Mn}/u.test(ch)) {
      // Non-spacing combining marks (Indic matras, nukta, virama/halant) add no advance width.
      continue;
    }
    if (/\p{Mc}/u.test(ch)) {
      // Spacing combining marks (Indic vowel signs like ा ी া ீ ா ி) add partial width.
      units += 0.26;
    } else if (ch === ' ') {
      units += 0.3;
    } else if (/[\u0900-\u0D7F]/.test(ch)) {
      // Indic script glyphs are slightly wider on average than narrow Latin letters.
      units += 0.68;
    } else if (/[A-ZMW]/.test(ch)) {
      units += 0.66;
    } else {
      units += 0.56;
    }
  }
  return units * fontSize;
}

let measureCanvas: HTMLCanvasElement | null = null;
let measureCtx: CanvasRenderingContext2D | null = null;

/**
 * Measure text width using an offscreen canvas when fonts are loaded in a browser.
 * Falls back to the deterministic `estimateTextWidth()` in SSR/Vitest environments.
 */
export function measureTextWidth(text: string, font: string, fontSize: number): number {
  if (
    typeof document !== 'undefined' &&
    typeof document.createElement === 'function' &&
    typeof document.fonts !== 'undefined' &&
    document.fonts.status === 'loaded'
  ) {
    try {
      if (!measureCanvas) {
        measureCanvas = document.createElement('canvas');
        measureCtx = measureCanvas.getContext('2d');
      }
      if (measureCtx) {
        measureCtx.font = font;
        const measured = measureCtx.measureText(text).width;
        if (Number.isFinite(measured) && measured > 0) {
          return measured;
        }
      }
    } catch {
      // Fall through to deterministic estimator.
    }
  }
  return estimateTextWidth(text, fontSize);
}
