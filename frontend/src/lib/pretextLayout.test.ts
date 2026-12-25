import { describe, expect, it } from 'vitest';
import {
  layoutAroundObstacle,
  measurePretextWidth,
  PRETEXT_BODY_FONT,
} from './pretextLayout';

describe('pretextLayout', () => {
  it('measures text width and returns a positive number', () => {
    const width = measurePretextWidth('Ravi walked', PRETEXT_BODY_FONT, 16);
    expect(width).toBeGreaterThan(0);
  });

  it('falls back gracefully when fonts/Canvas are unavailable', () => {
    const originalOffscreen = globalThis.OffscreenCanvas;
    const originalDocument = globalThis.document;
    // Simulate SSR/headless: no OffscreenCanvas and no document.
    // @ts-expect-error test-only override
    delete globalThis.OffscreenCanvas;
    // @ts-expect-error test-only override
    globalThis.document = undefined;
    try {
      const width = measurePretextWidth('रवि', '16px serif', 16);
      expect(width).toBeGreaterThan(0);
      expect(layoutAroundObstacle('Ravi walked', 300, 24, null)).toEqual([]);
    } finally {
      globalThis.OffscreenCanvas = originalOffscreen;
      globalThis.document = originalDocument;
    }
  });

  it('flows lines around a lifted card obstacle without overlap', () => {
    const text =
      'Ravi walked through the misty lane holding a small lantern while Meera waited near the old bridge.';
    const columnWidth = 320;
    const lineHeight = 24;
    const obstacle = { top: 0, bottom: 72, width: 140 };
    const lines = layoutAroundObstacle(text, columnWidth, lineHeight, obstacle);
    expect(lines.length).toBeGreaterThan(1);
    // Lines beside the obstacle are narrower than the full column width.
    const beside = lines.filter((line) => line.y < obstacle.bottom);
    expect(beside.length).toBeGreaterThan(0);
    for (const line of beside) {
      expect(line.width).toBeLessThanOrEqual(columnWidth - obstacle.width + 1);
    }
    // Rejoining the lines reproduces the original words (no lost/duplicated text).
    expect(lines.map((l) => l.text).join(' ').replace(/\s+/g, ' ').trim()).toBe(
      text.replace(/\s+/g, ' ').trim()
    );
  });
});
