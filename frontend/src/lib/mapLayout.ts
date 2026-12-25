import type { StoryCharacter, StoryRelationship } from '../types/panna';
import { measureTextWidth } from './textWidth';
import { measurePretextWidth } from './pretextLayout';

export { measureTextWidth };

export interface RectBox {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface PositionedNode {
  id: string;
  canonicalName: string;
  uncertain: boolean;
  shortBio: string;
  aliases: string[];
  cx: number;
  cy: number;
  radius: number;
  circlePath: string;
  labelLines: string[];
  labelY: number;
  labelLineHeight: number;
  labelFontSize: number;
  bounds: RectBox;
}

export interface PositionedEdge {
  key: string;
  from: string;
  to: string;
  label: string;
  path: string;
  labelX: number;
  labelY: number;
  labelWidth: number;
  labelHeight: number;
  labelFontSize: number;
  labelBox: RectBox;
}

export interface StoryMapLayout {
  width: number;
  height: number;
  nodes: PositionedNode[];
  edges: PositionedEdge[];
}

export interface AnchorPoint {
  cx: number;
  cy: number;
}

export interface LayoutOptions {
  width?: number;
  height?: number;
  previousAnchors?: Record<string, AnchorPoint>;
}

const MAX_DISPLAY_CHARACTERS = 8;
const MAX_LABEL_WORDS = 3;
const VIEW_MARGIN = 22;

function hashString(seed: string): number {
  let h = 2166136261;
  for (let i = 0; i < seed.length; i += 1) {
    h ^= seed.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

function makeRng(seed: string): () => number {
  let state = hashString(seed) || 1;
  return () => {
    state = (Math.imul(state, 1664525) + 1013904223) >>> 0;
    return state / 0xffffffff;
  };
}

function trimEdgeLabel(raw: string): string {
  return raw
    .trim()
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, MAX_LABEL_WORDS)
    .join(' ');
}

function wrapCharacterName(name: string, maxCharsPerLine: number): string[] {
  const words = name.trim().split(/\s+/).filter(Boolean);
  if (words.length === 0) {
    return ['?'];
  }
  const lines: string[] = [];
  let current = words[0];
  for (let i = 1; i < words.length; i += 1) {
    const candidate = `${current} ${words[i]}`;
    if (candidate.length <= maxCharsPerLine && lines.length < 1) {
      current = candidate;
    } else {
      lines.push(current);
      current = words[i];
    }
  }
  lines.push(current);
  if (lines.length <= 2) {
    return lines;
  }
  return [lines[0], `${lines.slice(1).join(' ').slice(0, maxCharsPerLine)}…`];
}

function boxesOverlap(a: RectBox, b: RectBox, pad = 0): boolean {
  return (
    a.x - pad < b.x + b.width &&
    a.x + a.width + pad > b.x &&
    a.y - pad < b.y + b.height &&
    a.y + a.height + pad > b.y
  );
}

function overlapArea(a: RectBox, b: RectBox, pad = 0): number {
  const xOverlap = Math.min(a.x + a.width + pad, b.x + b.width) - Math.max(a.x - pad, b.x);
  const yOverlap = Math.min(a.y + a.height + pad, b.y + b.height) - Math.max(a.y - pad, b.y);
  if (xOverlap <= 0 || yOverlap <= 0) {
    return 0;
  }
  return xOverlap * yOverlap;
}

function pointToSegmentDistance(
  px: number,
  py: number,
  ax: number,
  ay: number,
  bx: number,
  by: number
): number {
  const dx = bx - ax;
  const dy = by - ay;
  const lenSq = dx * dx + dy * dy;
  if (lenSq < 1e-6) {
    return Math.hypot(px - ax, py - ay);
  }
  const t = Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / lenSq));
  return Math.hypot(px - (ax + t * dx), py - (ay + t * dy));
}

function buildRoughCirclePath(cx: number, cy: number, radius: number, seed: string): string {
  const rng = makeRng(`circle:${seed}`);
  const segments = 20;
  const pts: Array<[number, number]> = [];
  for (let i = 0; i < segments; i += 1) {
    const angle = (i / segments) * Math.PI * 2;
    const jitter = 1 + (rng() - 0.5) * 0.055;
    pts.push([cx + Math.cos(angle) * radius * jitter, cy + Math.sin(angle) * radius * jitter]);
  }
  const startMidX = (pts[segments - 1][0] + pts[0][0]) / 2;
  const startMidY = (pts[segments - 1][1] + pts[0][1]) / 2;
  const parts: string[] = [`M ${startMidX.toFixed(1)} ${startMidY.toFixed(1)}`];
  for (let i = 0; i < segments; i += 1) {
    const curr = pts[i];
    const next = pts[(i + 1) % segments];
    const midX = (curr[0] + next[0]) / 2;
    const midY = (curr[1] + next[1]) / 2;
    parts.push(`Q ${curr[0].toFixed(1)} ${curr[1].toFixed(1)} ${midX.toFixed(1)} ${midY.toFixed(1)}`);
  }
  parts.push('Z');
  return parts.join(' ');
}

function countCircularCrossings(
  order: string[],
  edges: Array<{ from: string; to: string }>
): number {
  const pos = new Map<string, number>();
  order.forEach((id, idx) => pos.set(id, idx));

  let crossings = 0;
  for (let i = 0; i < edges.length; i += 1) {
    const a1 = pos.get(edges[i].from);
    const b1 = pos.get(edges[i].to);
    if (a1 === undefined || b1 === undefined) {
      continue;
    }
    const [u1, v1] = a1 < b1 ? [a1, b1] : [b1, a1];
    for (let j = i + 1; j < edges.length; j += 1) {
      const a2 = pos.get(edges[j].from);
      const b2 = pos.get(edges[j].to);
      if (a2 === undefined || b2 === undefined) {
        continue;
      }
      if (u1 === a2 || u1 === b2 || v1 === a2 || v1 === b2) {
        continue;
      }
      const [u2, v2] = a2 < b2 ? [a2, b2] : [b2, a2];
      if ((u1 < u2 && u2 < v1 && v1 < v2) || (u2 < u1 && u1 < v2 && v2 < v1)) {
        crossings += 1;
      }
    }
  }
  return crossings;
}

function optimizeRingOrder(
  ids: string[],
  edges: Array<{ from: string; to: string }>
): string[] {
  if (ids.length <= 3 || edges.length <= 1) {
    return ids;
  }
  const order = [...ids];
  let best = countCircularCrossings(order, edges);
  for (let pass = 0; pass < 4; pass += 1) {
    let improved = false;
    for (let i = 0; i < order.length - 1; i += 1) {
      for (let j = i + 1; j < order.length; j += 1) {
        const tmp = order[i];
        order[i] = order[j];
        order[j] = tmp;
        const score = countCircularCrossings(order, edges);
        if (score < best) {
          best = score;
          improved = true;
        } else {
          order[j] = order[i];
          order[i] = tmp;
        }
      }
    }
    if (!improved || best === 0) {
      break;
    }
  }
  return order;
}

function ellipseGeometry(
  width: number,
  height: number,
  radius: number,
  labelAllowanceBottom: number
): { cx: number; cy: number; availRx: number; availRy: number } {
  const isCompact = width < height;
  const cx = width / 2;
  const topPad = VIEW_MARGIN + radius + 18;
  const bottomPad = VIEW_MARGIN + radius + labelAllowanceBottom;
  const sidePad = VIEW_MARGIN + radius + (isCompact ? 26 : 52);
  const availRx = Math.max(0, (width - sidePad * 2) / 2);
  const availRy = Math.max(0, (height - topPad - bottomPad) / 2);
  const cy = topPad + availRy;
  return { cx, cy, availRx, availRy };
}

/** Return `count` angles at the centers of the largest open gaps between existing angles. */
function largestGapAngles(existingAngles: number[], count: number): number[] {
  if (existingAngles.length === 0) {
    const start = -Math.PI / 2;
    return Array.from({ length: count }, (_, i) => start + (i / count) * Math.PI * 2);
  }
  const sorted = [...existingAngles].sort((a, b) => a - b);
  const gaps: Array<{ start: number; size: number }> = [];
  for (let i = 0; i < sorted.length; i += 1) {
    const a = sorted[i];
    const b = i + 1 < sorted.length ? sorted[i + 1] : sorted[0] + Math.PI * 2;
    gaps.push({ start: a, size: b - a });
  }
  gaps.sort((a, b) => b.size - a.size);
  const result: number[] = [];
  for (let i = 0; i < count; i += 1) {
    const gap = gaps[i % gaps.length];
    const fraction = (Math.floor(i / gaps.length) + 1) / (Math.floor(i / gaps.length) + 2);
    result.push(gap.start + gap.size * fraction);
  }
  return result;
}

function initialRingSlots(
  count: number,
  width: number,
  height: number,
  radius: number,
  labelAllowanceBottom: number
): Array<{ x: number; y: number }> {
  const isCompact = width < height;
  const cx = width / 2;
  const topPad = VIEW_MARGIN + radius + 18;
  const bottomPad = VIEW_MARGIN + radius + labelAllowanceBottom;
  const sidePad = VIEW_MARGIN + radius + (isCompact ? 26 : 52);
  const availRx = Math.max(0, (width - sidePad * 2) / 2);
  const availRy = Math.max(0, (height - topPad - bottomPad) / 2);
  const cy = topPad + availRy;

  if (count === 1) {
    return [{ x: cx, y: cy }];
  }
  if (count === 2) {
    if (isCompact) {
      const gap = Math.min(availRy * 0.68, 128);
      return [
        { x: cx, y: cy - gap },
        { x: cx, y: cy + gap },
      ];
    }
    const gap = Math.min(availRx * 0.68, 195);
    return [
      { x: cx - gap, y: cy },
      { x: cx + gap, y: cy },
    ];
  }
  if (count === 3) {
    const rx = Math.min(availRx * 0.85, isCompact ? 132 : 240);
    const ry = Math.min(availRy * 0.85, isCompact ? 165 : 155);
    return [
      { x: cx, y: cy - ry * 0.88 },
      { x: cx - rx, y: cy + ry * 0.72 },
      { x: cx + rx, y: cy + ry * 0.72 },
    ];
  }

  // Balanced ellipse starting at top-center, slightly wider horizontally on desktop.
  const startAngle = -Math.PI / 2;
  const slots: Array<{ x: number; y: number }> = [];
  for (let i = 0; i < count; i += 1) {
    const angle = startAngle + (i / count) * Math.PI * 2;
    slots.push({
      x: cx + Math.cos(angle) * availRx,
      y: cy + Math.sin(angle) * availRy,
    });
  }
  return slots;
}

function buildNodeBounds(
  cx: number,
  cy: number,
  radius: number,
  labelLines: string[],
  labelFontSize: number,
  labelLineHeight: number,
  uncertain: boolean
): RectBox {
  const maxLineWidth = Math.max(
    radius * 2 + (uncertain ? 14 : 0),
    ...labelLines.map((line) => measurePretextWidth(line, `${labelFontSize}px serif`, labelFontSize) + 12)
  );
  const labelGap = 9;
  const labelHeight = labelLines.length * labelLineHeight;
  const topOffset = radius + (uncertain ? 10 : 4);
  const bottomOffset = radius + labelGap + labelHeight;
  return {
    x: cx - maxLineWidth / 2,
    y: cy - topOffset,
    width: maxLineWidth,
    height: topOffset + bottomOffset,
  };
}

function evalBezier(
  t: number,
  x0: number,
  y0: number,
  cx: number,
  cy: number,
  x1: number,
  y1: number
): { x: number; y: number } {
  const mt = 1 - t;
  return {
    x: mt * mt * x0 + 2 * mt * t * cx + t * t * x1,
    y: mt * mt * y0 + 2 * mt * t * cy + t * t * y1,
  };
}

/**
 * Deterministic, collision-free layout for up to 8 characters and 1–3 word edge labels.
 * Keeps every node circle, character name, '?' badge, and edge label inside viewBox bounds.
 */
export function computeStoryMapLayout(
  characters: StoryCharacter[],
  relationships: StoryRelationship[],
  options: LayoutOptions = {}
): StoryMapLayout {
  const width = options.width ?? 900;
  const height = options.height ?? 560;
  const isCompact = width < height;

  const activeChars = characters.slice(0, MAX_DISPLAY_CHARACTERS);
  if (activeChars.length === 0) {
    return { width, height, nodes: [], edges: [] };
  }

  const count = activeChars.length;
  const baseRadius =
    count <= 2
      ? isCompact ? 34 : 38
      : count <= 4
        ? isCompact ? 29 : 34
        : count <= 6
          ? isCompact ? 24 : 29
          : isCompact ? 21 : 25;

  const labelFontSize =
    count <= 4 ? (isCompact ? 14 : 15) : isCompact ? 12.5 : 13.5;
  const labelLineHeight = labelFontSize * 1.28;
  const edgeLabelFontSize =
    count <= 4 ? (isCompact ? 11.5 : 12.5) : isCompact ? 10 : 11;

  const activeIds = new Set(activeChars.map((c) => c.id));
  const validRels = relationships.filter(
    (rel) =>
      rel.from !== rel.to &&
      activeIds.has(rel.from) &&
      activeIds.has(rel.to) &&
      trimEdgeLabel(rel.label).length > 0
  );

  // Deduplicate parallel edges deterministically into stable pairs.
  const seenEdgePairs = new Set<string>();
  const uniqueRels: Array<{ from: string; to: string; label: string; key: string }> = [];
  for (const rel of validRels) {
    const pairKey = [rel.from, rel.to].sort().join('--');
    const edgeKey = seenEdgePairs.has(pairKey) ? `${rel.from}->${rel.to}:${uniqueRels.length}` : `${rel.from}->${rel.to}`;
    seenEdgePairs.add(pairKey);
    uniqueRels.push({
      from: rel.from,
      to: rel.to,
      label: trimEdgeLabel(rel.label),
      key: edgeKey,
    });
  }

  const sortedIds = activeChars.map((c) => c.id).sort((a, b) => a.localeCompare(b));
  const orderedIds = optimizeRingOrder(sortedIds, uniqueRels);
  const charById = new Map(activeChars.map((c) => [c.id, c]));

  const maxCharsPerLine = isCompact ? 11 : 15;
  const labelAllowanceBottom = labelLineHeight * 2 + 22;
  const slots = initialRingSlots(count, width, height, baseRadius, labelAllowanceBottom);

  interface WorkingNode {
    char: StoryCharacter;
    cx: number;
    cy: number;
    radius: number;
    labelLines: string[];
    bounds: RectBox;
    anchor: AnchorPoint | null;
  }

  const previousAnchors = options.previousAnchors;
  const hasPreviousAnchors =
    previousAnchors !== undefined &&
    orderedIds.some((id) => previousAnchors[id] !== undefined);

  // Warm-start: keep returning characters near their prior (cx, cy) and place only
  // newly introduced characters into the largest open angular gaps around the ellipse.
  const warmSlots = new Map<string, { x: number; y: number }>();
  if (hasPreviousAnchors && previousAnchors) {
    const ellipse = ellipseGeometry(width, height, baseRadius, labelAllowanceBottom);
    const returningAngles: number[] = [];
    for (const id of orderedIds) {
      const prev = previousAnchors[id];
      if (prev) {
        warmSlots.set(id, { x: prev.cx, y: prev.cy });
        const angle = Math.atan2(
          (prev.cy - ellipse.cy) / Math.max(1, ellipse.availRy),
          (prev.cx - ellipse.cx) / Math.max(1, ellipse.availRx)
        );
        returningAngles.push(angle);
      }
    }
    const newIds = orderedIds.filter((id) => !previousAnchors[id]);
    if (newIds.length > 0) {
      const gapAngles = largestGapAngles(returningAngles, newIds.length);
      newIds.forEach((id, idx) => {
        const angle = gapAngles[idx];
        warmSlots.set(id, {
          x: ellipse.cx + Math.cos(angle) * ellipse.availRx,
          y: ellipse.cy + Math.sin(angle) * ellipse.availRy,
        });
      });
    }
  }

  const working: WorkingNode[] = orderedIds.map((id, idx) => {
    const char = charById.get(id)!;
    const labelLines = wrapCharacterName(char.canonical_name, maxCharsPerLine);
    const slot = warmSlots.get(id) ?? slots[idx];
    const anchor = hasPreviousAnchors && previousAnchors?.[id] ? previousAnchors[id] : null;
    const bounds = buildNodeBounds(
      slot.x,
      slot.y,
      baseRadius,
      labelLines,
      labelFontSize,
      labelLineHeight,
      char.uncertain
    );
    return { char, cx: slot.x, cy: slot.y, radius: baseRadius, labelLines, bounds, anchor };
  });

  const refreshBounds = (node: WorkingNode) => {
    node.bounds = buildNodeBounds(
      node.cx,
      node.cy,
      node.radius,
      node.labelLines,
      labelFontSize,
      labelLineHeight,
      node.char.uncertain
    );
  };

  const clampNode = (node: WorkingNode) => {
    refreshBounds(node);
    if (node.bounds.x < VIEW_MARGIN) {
      node.cx += VIEW_MARGIN - node.bounds.x;
    }
    if (node.bounds.x + node.bounds.width > width - VIEW_MARGIN) {
      node.cx -= node.bounds.x + node.bounds.width - (width - VIEW_MARGIN);
    }
    if (node.bounds.y < VIEW_MARGIN) {
      node.cy += VIEW_MARGIN - node.bounds.y;
    }
    if (node.bounds.y + node.bounds.height > height - VIEW_MARGIN) {
      node.cy -= node.bounds.y + node.bounds.height - (height - VIEW_MARGIN);
    }
    refreshBounds(node);
  };

  // Iterative collision resolution between full node+name bounding boxes.
  const nodePadding = isCompact ? 12 : 18;
  const maxIterations = hasPreviousAnchors ? 32 : 60;
  for (let iter = 0; iter < maxIterations; iter += 1) {
    let moved = false;
    for (let i = 0; i < working.length; i += 1) {
      for (let j = i + 1; j < working.length; j += 1) {
        const a = working[i];
        const b = working[j];
        if (!boxesOverlap(a.bounds, b.bounds, nodePadding)) {
          continue;
        }
        let dx = b.cx - a.cx;
        let dy = b.cy - a.cy;
        const dist = Math.hypot(dx, dy);
        if (dist < 0.01) {
          dx = 1;
          dy = 0.25;
        } else {
          dx /= dist;
          dy /= dist;
        }
        const push = 4.5;
        a.cx -= dx * push;
        a.cy -= dy * push;
        b.cx += dx * push;
        b.cy += dy * push;
        clampNode(a);
        clampNode(b);
        moved = true;
      }
    }
    // Gentle anchor-restoring pull on returning nodes so readers retain spatial memory.
    if (hasPreviousAnchors) {
      for (const node of working) {
        if (node.anchor) {
          node.cx += (node.anchor.cx - node.cx) * 0.12;
          node.cy += (node.anchor.cy - node.cy) * 0.12;
          clampNode(node);
        }
      }
    }
    working.forEach(clampNode);
    if (!moved) {
      break;
    }
  }

  const nodeById = new Map<string, WorkingNode>(working.map((n) => [n.char.id, n]));
  const positionedNodes: PositionedNode[] = working.map((node) => ({
    id: node.char.id,
    canonicalName: node.char.canonical_name,
    uncertain: node.char.uncertain,
    shortBio: node.char.short_bio,
    aliases: node.char.aliases,
    cx: node.cx,
    cy: node.cy,
    radius: node.radius,
    circlePath: buildRoughCirclePath(node.cx, node.cy, node.radius, node.char.id),
    labelLines: node.labelLines,
    labelY: node.cy + node.radius + 9 + labelFontSize * 0.92,
    labelLineHeight,
    labelFontSize,
    bounds: node.bounds,
  }));

  // Compute curved edges and non-overlapping label rects.
  const placedLabelBoxes: RectBox[] = [];
  const positionedEdges: PositionedEdge[] = [];
  const pairSeenCount = new Map<string, number>();

  for (const rel of uniqueRels) {
    const src = nodeById.get(rel.from)!;
    const dst = nodeById.get(rel.to)!;
    const dx = dst.cx - src.cx;
    const dy = dst.cy - src.cy;
    const len = Math.hypot(dx, dy) || 1;
    const ux = dx / len;
    const uy = dy / len;
    const nx = -uy;
    const ny = ux;

    const startX = src.cx + ux * (src.radius + 3);
    const startY = src.cy + uy * (src.radius + 3);
    // Leave room for the directional arrowhead so it touches the perimeter cleanly.
    const endX = dst.cx - ux * (dst.radius + 8);
    const endY = dst.cy - uy * (dst.radius + 8);

    const midX = (startX + endX) / 2;
    const midY = (startY + endY) / 2;

    const pairKey = [rel.from, rel.to].sort().join('--');
    const parallelIdx = pairSeenCount.get(pairKey) ?? 0;
    pairSeenCount.set(pairKey, parallelIdx + 1);

    // Choose curve bend direction that steers clearest of intermediate nodes.
    let bendSign = parallelIdx % 2 === 0 ? 1 : -1;
    if (parallelIdx === 0) {
      let negRisk = 0;
      let posRisk = 0;
      for (const other of working) {
        if (other.char.id === rel.from || other.char.id === rel.to) {
          continue;
        }
        const dLine = pointToSegmentDistance(other.cx, other.cy, startX, startY, endX, endY);
        if (dLine < other.radius + 54) {
          const side = (other.cx - midX) * nx + (other.cy - midY) * ny;
          if (side >= 0) {
            posRisk += other.radius + 54 - dLine;
          } else {
            negRisk += other.radius + 54 - dLine;
          }
        }
      }
      bendSign = posRisk <= negRisk ? 1 : -1;
    }

    const baseCurve = Math.min(48, Math.max(12, len * 0.09)) + parallelIdx * 30;
    const rng = makeRng(`edge:${rel.key}`);
    const ctrlOffset = bendSign * baseCurve + (rng() - 0.5) * 4;
    const ctrlX = Math.max(
      VIEW_MARGIN,
      Math.min(width - VIEW_MARGIN, midX + nx * ctrlOffset)
    );
    const ctrlY = Math.max(
      VIEW_MARGIN,
      Math.min(height - VIEW_MARGIN, midY + ny * ctrlOffset)
    );

    const labelWidth = Math.min(
      isCompact ? 118 : 148,
      Math.max(40, measurePretextWidth(rel.label, `${edgeLabelFontSize}px serif`, edgeLabelFontSize) + 12)
    );
    const labelHeight = edgeLabelFontSize + 8;

    // Score candidate label anchors along the curve and subtle perpendicular offsets.
    const tCandidates = [0.5, 0.36, 0.64, 0.28, 0.72, 0.43, 0.57];
    const perpCandidates = [0, 14, -14, 28, -28, 42, -42];

    let bestScore = Number.POSITIVE_INFINITY;
    let bestBox: RectBox = {
      x: midX - labelWidth / 2,
      y: midY - labelHeight / 2,
      width: labelWidth,
      height: labelHeight,
    };
    let bestLx = midX;
    let bestLy = midY;

    for (const t of tCandidates) {
      const anchor = evalBezier(t, startX, startY, ctrlX, ctrlY, endX, endY);
      for (const perp of perpCandidates) {
        const lx = Math.max(
          VIEW_MARGIN + labelWidth / 2,
          Math.min(width - VIEW_MARGIN - labelWidth / 2, anchor.x + nx * perp)
        );
        const ly = Math.max(
          VIEW_MARGIN + labelHeight / 2,
          Math.min(height - VIEW_MARGIN - labelHeight / 2, anchor.y + ny * perp)
        );
        const box: RectBox = {
          x: lx - labelWidth / 2,
          y: ly - labelHeight / 2,
          width: labelWidth,
          height: labelHeight,
        };

        let score = Math.abs(t - 0.5) * 320 + Math.abs(perp) * 1.6;
        for (const node of working) {
          score += overlapArea(box, node.bounds, 5) * 28;
        }
        for (const placed of placedLabelBoxes) {
          score += overlapArea(box, placed, 4) * 34;
        }
        if (score < bestScore) {
          bestScore = score;
          bestBox = box;
          bestLx = lx;
          bestLy = ly;
        }
      }
    }

    placedLabelBoxes.push(bestBox);
    positionedEdges.push({
      key: rel.key,
      from: rel.from,
      to: rel.to,
      label: rel.label,
      path: `M ${startX.toFixed(1)} ${startY.toFixed(1)} Q ${ctrlX.toFixed(1)} ${ctrlY.toFixed(1)} ${endX.toFixed(1)} ${endY.toFixed(1)}`,
      labelX: bestLx,
      labelY: bestLy,
      labelWidth,
      labelHeight,
      labelFontSize: edgeLabelFontSize,
      labelBox: bestBox,
    });
  }

  return {
    width,
    height,
    nodes: positionedNodes,
    edges: positionedEdges,
  };
}

/**
 * Return the subset of element keys that have not been rendered before (for ink draw-in).
 * Keys are prefixed (`node:<id>` / `edge:<key>`) so node and edge namespaces never collide.
 */
export function collectNewElementKeys(
  seen: Set<string>,
  nodeIds: string[],
  edgeKeys: string[]
): Set<string> {
  const fresh = new Set<string>();
  for (const id of nodeIds) {
    const key = `node:${id}`;
    if (!seen.has(key)) {
      fresh.add(key);
    }
  }
  for (const key of edgeKeys) {
    const edgeKey = `edge:${key}`;
    if (!seen.has(edgeKey)) {
      fresh.add(edgeKey);
    }
  }
  return fresh;
}

export interface LayoutIssues {
  nodeOverlaps: Array<[string, string]>;
  labelNodeOverlaps: Array<[string, string]>;
  labelLabelOverlaps: Array<[string, string]>;
  clippedNodes: string[];
  clippedLabels: string[];
}

/**
 * Audit helper confirming zero overlaps and zero viewBox clipping.
 */
export function findLayoutIssues(layout: StoryMapLayout): LayoutIssues {
  const nodeOverlaps: Array<[string, string]> = [];
  const labelNodeOverlaps: Array<[string, string]> = [];
  const labelLabelOverlaps: Array<[string, string]> = [];
  const clippedNodes: string[] = [];
  const clippedLabels: string[] = [];

  for (let i = 0; i < layout.nodes.length; i += 1) {
    const a = layout.nodes[i];
    if (
      a.bounds.x < 0 ||
      a.bounds.y < 0 ||
      a.bounds.x + a.bounds.width > layout.width ||
      a.bounds.y + a.bounds.height > layout.height
    ) {
      clippedNodes.push(a.id);
    }
    for (let j = i + 1; j < layout.nodes.length; j += 1) {
      const b = layout.nodes[j];
      if (boxesOverlap(a.bounds, b.bounds, 0)) {
        nodeOverlaps.push([a.id, b.id]);
      }
    }
  }

  for (let i = 0; i < layout.edges.length; i += 1) {
    const e = layout.edges[i];
    if (
      e.labelBox.x < 0 ||
      e.labelBox.y < 0 ||
      e.labelBox.x + e.labelBox.width > layout.width ||
      e.labelBox.y + e.labelBox.height > layout.height
    ) {
      clippedLabels.push(e.key);
    }
    for (const node of layout.nodes) {
      if (boxesOverlap(e.labelBox, node.bounds, 0)) {
        labelNodeOverlaps.push([e.key, node.id]);
      }
    }
    for (let j = i + 1; j < layout.edges.length; j += 1) {
      const e2 = layout.edges[j];
      if (boxesOverlap(e.labelBox, e2.labelBox, 0)) {
        labelLabelOverlaps.push([e.key, e2.key]);
      }
    }
  }

  return {
    nodeOverlaps,
    labelNodeOverlaps,
    labelLabelOverlaps,
    clippedNodes,
    clippedLabels,
  };
}
