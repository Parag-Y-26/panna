/**
 * Deterministic Canvas measureText shim for Vitest (Node/jsdom, no native canvas).
 * Gives @chenglou/pretext stable, font-size-aware widths so layout tests are reproducible.
 */

function parseFontSize(font: string): number {
  const match = /(\d+(?:\.\d+)?)px/.exec(font);
  return match ? Number(match[1]) : 16;
}

function measureWidth(text: string, font: string): number {
  const size = parseFontSize(font);
  let units = 0;
  for (const ch of text) {
    if (/\p{Mn}/u.test(ch)) {
      continue;
    }
    if (/\p{Mc}/u.test(ch)) {
      units += 0.26;
    } else if (ch === ' ') {
      units += 0.3;
    } else if (/[\u0900-\u0D7F]/.test(ch)) {
      units += 0.68;
    } else if (/[A-ZMW]/.test(ch)) {
      units += 0.66;
    } else {
      units += 0.56;
    }
  }
  return units * size;
}

class MockCanvasContext2D {
  font = '16px serif';
  letterSpacing = '0px';

  measureText(text: string): TextMetrics {
    const width = measureWidth(text, this.font);
    return {
      width,
      actualBoundingBoxLeft: 0,
      actualBoundingBoxRight: width,
      actualBoundingBoxAscent: 0,
      actualBoundingBoxDescent: 0,
      fontBoundingBoxAscent: 0,
      fontBoundingBoxDescent: 0,
    } as TextMetrics;
  }
}

class MockOffscreenCanvas {
  width: number;
  height: number;

  constructor(width = 1, height = 1) {
    this.width = width;
    this.height = height;
  }

  getContext(kind: string): MockCanvasContext2D | null {
    return kind === '2d' ? new MockCanvasContext2D() : null;
  }
}

if (typeof globalThis.OffscreenCanvas === 'undefined') {
  (globalThis as unknown as { OffscreenCanvas: typeof MockOffscreenCanvas }).OffscreenCanvas =
    MockOffscreenCanvas;
}

if (typeof globalThis.document !== 'undefined') {
  const originalCreateElement = globalThis.document.createElement.bind(globalThis.document);
  globalThis.document.createElement = ((tagName: string, options?: ElementCreationOptions) => {
    if (tagName.toLowerCase() === 'canvas') {
      const canvas = originalCreateElement(tagName, options) as HTMLCanvasElement;
      if (typeof canvas.getContext !== 'function' || !canvas.getContext('2d')) {
        (canvas as unknown as { getContext: (kind: string) => unknown }).getContext = (kind: string) =>
          kind === '2d' ? new MockCanvasContext2D() : null;
      }
      return canvas;
    }
    return originalCreateElement(tagName, options);
  }) as typeof globalThis.document.createElement;
}

// jsdom in this Vitest build can expose an undefined localStorage; provide a minimal shim.
if (typeof globalThis.window !== 'undefined' && !globalThis.window.localStorage) {
  const store = new Map<string, string>();
  const shim = {
    getItem: (key: string) => (store.has(key) ? store.get(key)! : null),
    setItem: (key: string, value: string) => {
      store.set(key, String(value));
    },
    removeItem: (key: string) => {
      store.delete(key);
    },
    clear: () => store.clear(),
    key: (index: number) => Array.from(store.keys())[index] ?? null,
    get length() {
      return store.size;
    },
  };
  Object.defineProperty(globalThis.window, 'localStorage', {
    value: shim,
    configurable: true,
  });
  Object.defineProperty(globalThis, 'localStorage', {
    value: shim,
    configurable: true,
  });
}
