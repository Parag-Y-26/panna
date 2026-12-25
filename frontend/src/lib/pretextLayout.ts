import {
  layoutNextLineRange,
  materializeLineRange,
  measureNaturalWidth,
  prepare,
  prepareWithSegments,
  type LayoutCursor,
  type PreparedTextWithSegments,
} from '@chenglou/pretext';
import { measureTextWidth as fallbackMeasureTextWidth } from './textWidth';

export const PRETEXT_SAMPLE_TEXT = 'Aa रवि தமிழ் বাংলা';
export const PRETEXT_BODY_FONT = "16px 'Literata', 'Noto Serif Devanagari', Georgia, serif";

let fontsReadyPromise: Promise<boolean> | null = null;

/** Await representative Latin + Indic font loading before measuring with Pretext. */
export function ensurePretextFonts(font: string = PRETEXT_BODY_FONT): Promise<boolean> {
  if (fontsReadyPromise) {
    return fontsReadyPromise;
  }
  fontsReadyPromise = (async () => {
    if (
      typeof document === 'undefined' ||
      typeof document.fonts === 'undefined' ||
      typeof document.fonts.load !== 'function'
    ) {
      return false;
    }
    try {
      await document.fonts.load(font, PRETEXT_SAMPLE_TEXT);
      return true;
    } catch {
      return false;
    }
  })();
  return fontsReadyPromise;
}

/** Reset the cached font-ready promise (for tests). */
export function resetPretextFontsCache(): void {
  fontsReadyPromise = null;
}

function canUsePretext(): boolean {
  return (
    typeof OffscreenCanvas !== 'undefined' ||
    (typeof document !== 'undefined' && typeof document.createElement === 'function')
  );
}

/**
 * Measure text width using Pretext's font-accurate metrics when available,
 * falling back to the deterministic estimator in SSR/headless environments.
 */
export function measurePretextWidth(text: string, font: string, fontSize: number): number {
  if (!canUsePretext()) {
    return fallbackMeasureTextWidth(text, font, fontSize);
  }
  try {
    const prepared = prepare(text, font);
    const width = measureNaturalWidth(prepared);
    if (Number.isFinite(width) && width > 0) {
      return width;
    }
  } catch {
    // Fall through to the deterministic estimator.
  }
  return fallbackMeasureTextWidth(text, font, fontSize);
}

export interface ObstacleBox {
  /** Top of the obstacle relative to the paragraph's first line. */
  top: number;
  /** Bottom of the obstacle relative to the paragraph's first line. */
  bottom: number;
  /** Width reserved on the right side while the line is beside the obstacle. */
  width: number;
}

export interface FlowedLine {
  text: string;
  width: number;
  y: number;
}

/**
 * Flow a paragraph around a lifted character card using Pretext's `layoutNextLineRange`.
 * Lines beside the obstacle are narrowed by `obstacle.width`; lines above/below use the
 * full column width. Returns the laid-out lines (empty when Pretext is unavailable).
 */
export function layoutAroundObstacle(
  text: string,
  columnWidth: number,
  lineHeight: number,
  obstacle: ObstacleBox | null,
  font: string = PRETEXT_BODY_FONT
): FlowedLine[] {
  if (!canUsePretext() || !text.trim()) {
    return [];
  }
  let prepared: PreparedTextWithSegments;
  try {
    prepared = prepareWithSegments(text, font);
  } catch {
    return [];
  }
  const lines: FlowedLine[] = [];
  let cursor: LayoutCursor = { segmentIndex: 0, graphemeIndex: 0 };
  let y = 0;
  // Bound the loop defensively (a paragraph is never thousands of lines).
  for (let guard = 0; guard < 500; guard += 1) {
    const besideObstacle =
      obstacle !== null && y + lineHeight > obstacle.top && y < obstacle.bottom;
    const availableWidth = besideObstacle
      ? Math.max(80, columnWidth - obstacle.width)
      : columnWidth;
    const range = layoutNextLineRange(prepared, availableWidth, cursor);
    if (range === null) {
      break;
    }
    const line = materializeLineRange(prepared, range);
    lines.push({ text: line.text, width: line.width, y });
    cursor = range.end;
    y += lineHeight;
  }
  return lines;
}
