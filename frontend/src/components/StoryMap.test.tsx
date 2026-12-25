import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { StoryMap } from './StoryMap';
import type { StoryGraph } from '../types/panna';

const GRAPH: StoryGraph = {
  characters: [
    { id: 'c1', canonical_name: 'Ravi', aliases: [], uncertain: false, short_bio: 'Boy' },
    { id: 'c2', canonical_name: 'Meera', aliases: [], uncertain: false, short_bio: 'Girl' },
  ],
  relationships: [{ from: 'c1', to: 'c2', label: 'met' }],
  events: ['Ravi met Meera.'],
  summary_lines: ['Ravi met Meera.'],
  archived_character_count: 0,
};

function render(graph: StoryGraph) {
  return renderToStaticMarkup(
    <StoryMap
      storyGraph={graph}
      explanationLanguage="en-IN"
      focusedCharacterId={null}
      focusedExplanation={null}
      dotState="listening"
      connectionNotice={null}
      onWake={() => undefined}
    />
  );
}

describe('StoryMap SVG upgrades', () => {
  it('renders arrowhead marker defs and applies markerEnd to edges', () => {
    const html = render(GRAPH);
    expect(html).toContain('id="panna-ink-arrow"');
    expect(html).toContain('id="panna-ink-arrow-focus"');
    expect(html).toContain('marker-end="url(#panna-ink-arrow)"');
  });

  it('applies the ink draw-in class to newly rendered nodes and edges', () => {
    const html = render(GRAPH);
    expect(html).toContain('story-map__ink-draw');
    expect(html).toContain('pathLength="1"');
  });

  it('renders archived-cast marginalia only when archived_character_count > 0', () => {
    expect(render(GRAPH)).not.toContain('story-map__archived');
    const withArchived = render({ ...GRAPH, archived_character_count: 3 });
    expect(withArchived).toContain('story-map__archived');
    expect(withArchived).toContain('and 3 earlier figures');
  });

  it('never renders a <button> element', () => {
    expect(render(GRAPH).toLowerCase()).not.toContain('<button');
  });
});
