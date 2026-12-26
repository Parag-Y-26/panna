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

function render(
  graph: StoryGraph,
  focusedCharacterId: string | null = null,
  focusedExplanation: string | null = null
) {
  return renderToStaticMarkup(
    <StoryMap
      storyGraph={graph}
      explanationLanguage="en-IN"
      focusedCharacterId={focusedCharacterId}
      focusedExplanation={focusedExplanation}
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
    expect(html).toContain('id="panna-ink-arrow-inferred"');
    expect(html).toContain('id="panna-ink-arrow-focus"');
    expect(html).toContain('marker-end="url(#panna-ink-arrow)"');
  });

  it('renders explicit edges as solid iron-gall ink without dashed styling or ~ prefix', () => {
    const html = render(GRAPH);
    const edgeMatch = html.match(/<g class="story-map__edge">([\s\S]*?)<\/g>/);
    expect(edgeMatch).not.toBeNull();
    const edgeMarkup = edgeMatch![1];
    expect(edgeMarkup).toContain('stroke-opacity="0.62"');
    expect(edgeMarkup).toContain('marker-end="url(#panna-ink-arrow)"');
    expect(edgeMarkup).not.toContain('stroke-dasharray=');
    expect(edgeMarkup).toContain('>met</text>');
    expect(edgeMarkup).not.toContain('~ met');
  });

  it('renders inferred edges dashed with softer arrow, ~ prefix, and basis <title>', () => {
    const inferredGraph: StoryGraph = {
      ...GRAPH,
      relationships: [
        {
          from: 'c1',
          to: 'c2',
          label: 'trusts',
          status: 'inferred',
          confidence: 0.65,
          basis: 'Ravi handed Meera the only lantern',
        },
      ],
    };
    const html = render(inferredGraph);
    expect(html).toContain('id="panna-ink-arrow-inferred"');
    const edgeMatch = html.match(/<g class="story-map__edge story-map__edge--inferred">([\s\S]*?)<\/g>/);
    expect(edgeMatch).not.toBeNull();
    const edgeMarkup = edgeMatch![1];
    expect(edgeMarkup).toContain('stroke-dasharray="5 4"');
    expect(edgeMarkup).toContain('stroke-opacity="0.42"');
    expect(edgeMarkup).toContain('marker-end="url(#panna-ink-arrow-inferred)"');
    expect(edgeMarkup).toContain('class="story-map__ink-fade"');
    expect(edgeMarkup).not.toContain('story-map__ink-draw');
    expect(edgeMarkup).toContain('>~ trusts</text>');
    expect(edgeMarkup).toContain('<title>Ravi handed Meera the only lantern</title>');
  });

  it('keeps inferred edges dashed while switching to the focus marker when spotlighted', () => {
    const inferredGraph: StoryGraph = {
      ...GRAPH,
      relationships: [
        {
          from: 'c1',
          to: 'c2',
          label: 'knows',
          status: 'inferred',
          confidence: 0.6,
          basis: '',
        },
      ],
    };
    const html = render(inferredGraph, 'c1', 'Ravi seems to know Meera.');
    const edgeMatch = html.match(
      /<g class="story-map__edge story-map__edge--inferred story-map__edge--spotlight">([\s\S]*?)<\/g>/
    );
    expect(edgeMatch).not.toBeNull();
    const edgeMarkup = edgeMatch![1];
    expect(edgeMarkup).toContain('stroke-dasharray="5 4"');
    expect(edgeMarkup).toContain('marker-end="url(#panna-ink-arrow-focus)"');
    expect(edgeMarkup).toContain('<title>Inferred from reading</title>');
  });

  it('renders scene_context directly beneath heading and omits it when absent or empty', () => {
    expect(render(GRAPH)).not.toContain('story-map__scene-context');
    expect(
      render({
        ...GRAPH,
        scene_context: { location: '   ', mood_or_time: null, key_objects: ['', '  '] },
      })
    ).not.toContain('story-map__scene-context');

    const withScene = render({
      ...GRAPH,
      scene_context: {
        location: 'Old bridge',
        mood_or_time: 'foggy night',
        key_objects: ['lantern'],
      },
    });
    expect(withScene).toMatch(
      /<\/header><p class="story-map__scene-context" lang="en-IN">Old bridge · foggy night · lantern<\/p>/
    );
  });

  it('renders focused character sceneLocation subtly alongside explanation when present', () => {
    const withLocation: StoryGraph = {
      ...GRAPH,
      characters: [
        {
          ...GRAPH.characters[0],
          scene_location: 'Old bridge',
        },
        GRAPH.characters[1],
      ],
    };
    const focusedHtml = render(withLocation, 'c1', 'Ravi is holding the lantern.');
    expect(focusedHtml).toContain('story-map__spotlight-location');
    expect(focusedHtml).toContain('Old bridge');
    expect(focusedHtml).toContain('Ravi is holding the lantern.');

    const withoutLocationHtml = render(GRAPH, 'c1', 'Ravi is walking north.');
    expect(withoutLocationHtml).not.toContain('story-map__spotlight-location');
    expect(withoutLocationHtml).toContain('Ravi is walking north.');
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
    const richGraph: StoryGraph = {
      ...GRAPH,
      characters: [
        { ...GRAPH.characters[0], scene_location: 'Old bridge' },
        GRAPH.characters[1],
      ],
      relationships: [
        {
          from: 'c1',
          to: 'c2',
          label: 'trusts',
          status: 'inferred',
          confidence: 0.65,
          basis: 'Shared the lantern',
        },
      ],
      scene_context: {
        location: 'Old bridge',
        mood_or_time: 'foggy night',
        key_objects: ['lantern'],
      },
      archived_character_count: 2,
    };
    expect(render(richGraph, 'c1', 'Ravi holds the lantern.').toLowerCase()).not.toContain(
      '<button'
    );
  });
});
