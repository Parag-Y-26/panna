import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import { computeStoryMapLayout, collectNewElementKeys, type AnchorPoint } from '../lib/mapLayout';
import { toHtmlLang } from '../lib/languageCodes';
import type { DotState, ExplanationLanguage, StoryGraph } from '../types/panna';

const LANGUAGE_TITLES: Record<ExplanationLanguage, string> = {
  'hi-IN': 'कहानी मानचित्र',
  'bn-IN': 'গল্পের মানচিত্র',
  'gu-IN': 'વાર્તા નકશો',
  'kn-IN': 'ಕಥೆಯ ನಕ್ಷೆ',
  'ml-IN': 'കഥാ ഭൂപടം',
  'mr-IN': 'कथेचा नकाशा',
  'od-IN': 'କାହାଣୀ ମାନଚିତ୍ର',
  'pa-IN': 'ਕਹਾਣੀ ਨਕਸ਼ਾ',
  'ta-IN': 'கதை வரைபடம்',
  'te-IN': 'కథా చిత్రం',
  'en-IN': 'Story Map',
};

interface StoryMapProps {
  storyGraph: StoryGraph;
  explanationLanguage: ExplanationLanguage;
  focusedCharacterId: string | null;
  focusedExplanation: string | null;
  dotState: DotState;
  connectionNotice: string | null;
  onWake: () => void;
}

function useCompactViewport(): boolean {
  const [compact, setCompact] = useState(() =>
    typeof window !== 'undefined' ? window.innerWidth < 680 : false
  );

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
      return;
    }
    const media = window.matchMedia('(max-width: 679px)');
    const handleChange = () => setCompact(media.matches);
    handleChange();
    media.addEventListener('change', handleChange);
    return () => media.removeEventListener('change', handleChange);
  }, []);

  return compact;
}

function formatSceneContextLine(sceneContext?: StoryGraph['scene_context']): string {
  if (!sceneContext) {
    return '';
  }
  const parts: string[] = [];
  const location = typeof sceneContext.location === 'string' ? sceneContext.location.trim() : '';
  if (location) {
    parts.push(location);
  }
  const moodOrTime =
    typeof sceneContext.mood_or_time === 'string' ? sceneContext.mood_or_time.trim() : '';
  if (moodOrTime) {
    parts.push(moodOrTime);
  }
  if (Array.isArray(sceneContext.key_objects)) {
    for (const item of sceneContext.key_objects) {
      const trimmed = typeof item === 'string' ? item.trim() : '';
      if (trimmed) {
        parts.push(trimmed);
      }
    }
  }
  return parts.join(' · ');
}

export function StoryMap({
  storyGraph,
  explanationLanguage,
  focusedCharacterId,
  focusedExplanation,
  dotState,
  connectionNotice,
  onWake,
}: StoryMapProps) {
  const isCompact = useCompactViewport();
  const isSleeping = dotState === 'sleeping';
  const isSpeaking = dotState === 'speaking';
  const isListening = dotState === 'listening';
  // Tap-to-fold while listening; tap-to-wake while sleeping; tap-to-interrupt while speaking.
  const isTappable = isSleeping || isSpeaking || isListening;

  // Remember last computed anchors so returning characters keep their spatial positions.
  const anchorsRef = useRef<Record<string, AnchorPoint>>({});
  const seenElementsRef = useRef<Set<string>>(new Set());

  const layout = useMemo(
    () =>
      computeStoryMapLayout(
        storyGraph.characters,
        storyGraph.relationships,
        {
          ...(isCompact ? { width: 440, height: 640 } : { width: 900, height: 560 }),
          previousAnchors: anchorsRef.current,
        }
      ),
    [storyGraph.characters, storyGraph.relationships, isCompact]
  );

  useEffect(() => {
    const next: Record<string, AnchorPoint> = {};
    for (const node of layout.nodes) {
      next[node.id] = { cx: node.cx, cy: node.cy };
    }
    anchorsRef.current = next;
  }, [layout.nodes]);

  // Clear anchor memory when the chapter resets (no characters remain).
  useEffect(() => {
    if (storyGraph.characters.length === 0) {
      anchorsRef.current = {};
      seenElementsRef.current.clear();
    }
  }, [storyGraph.characters.length]);

  const activeFocusId = useMemo(() => {
    if (!focusedCharacterId) {
      return null;
    }
    return layout.nodes.some((n) => n.id === focusedCharacterId) ? focusedCharacterId : null;
  }, [focusedCharacterId, layout.nodes]);

  const connectedToFocus = useMemo(() => {
    const ids = new Set<string>();
    if (!activeFocusId) {
      return ids;
    }
    ids.add(activeFocusId);
    for (const edge of layout.edges) {
      if (edge.from === activeFocusId) {
        ids.add(edge.to);
      } else if (edge.to === activeFocusId) {
        ids.add(edge.from);
      }
    }
    return ids;
  }, [activeFocusId, layout.edges]);

  const focusedNode = useMemo(
    () => layout.nodes.find((n) => n.id === activeFocusId) ?? null,
    [layout.nodes, activeFocusId]
  );

  const handleClick = () => {
    if (isTappable) {
      onWake();
    }
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    if (isTappable && (event.key === 'Enter' || event.key === ' ')) {
      event.preventDefault();
      event.stopPropagation();
      onWake();
    }
  };

  const mapHeading = LANGUAGE_TITLES[explanationLanguage] ?? 'Story Map';

  // Determine which nodes/edges are newly introduced this render (for ink draw-in).
  const freshKeys = useMemo(
    () =>
      collectNewElementKeys(
        seenElementsRef.current,
        layout.nodes.map((n) => n.id),
        layout.edges.map((e) => e.key)
      ),
    [layout.nodes, layout.edges]
  );

  useEffect(() => {
    for (const node of layout.nodes) {
      seenElementsRef.current.add(`node:${node.id}`);
    }
    for (const edge of layout.edges) {
      seenElementsRef.current.add(`edge:${edge.key}`);
    }
  }, [layout.nodes, layout.edges]);

  const archivedCount = storyGraph.archived_character_count ?? 0;
  const sceneContextLine = formatSceneContextLine(storyGraph.scene_context);

  return (
    <main
      className={
        isSleeping
          ? 'story-map story-map--sleeping'
          : isSpeaking
            ? 'story-map story-map--speaking'
            : 'story-map'
      }
    >
      <div
        className={
          isSleeping
            ? 'story-map__surface story-map--sleeping'
            : isSpeaking
              ? 'story-map__surface story-map--speaking'
              : 'story-map__surface'
        }
        role={isTappable ? 'button' : undefined}
        tabIndex={isTappable ? 0 : undefined}
        aria-label={
          isSleeping
            ? 'Tap page to wake Panna and resume listening'
            : isSpeaking
              ? 'Tap anywhere to interrupt Panna and return to reading'
              : isListening
                ? 'Tap to return to the printed page'
                : 'Story map page'
        }
        onClick={handleClick}
        onKeyDown={handleKeyDown}
      >
        <header className="story-map__heading">
          <span className="story-map__title">{mapHeading}</span>
        </header>
        {sceneContextLine ? (
          <p className="story-map__scene-context" lang={toHtmlLang(explanationLanguage)}>
            {sceneContextLine}
          </p>
        ) : null}

        <div className="story-map__body" lang={toHtmlLang(explanationLanguage)}>
          <section className="story-map__canvas-wrap" aria-label="Characters and relationships">
            {layout.nodes.length === 0 ? (
              <p className="story-map__empty">
                Read a few sentences aloud, then ask what just happened.
              </p>
            ) : (
              <svg
                className="story-map__svg"
                viewBox={`0 0 ${layout.width} ${layout.height}`}
                role="img"
                aria-label={`Story map with ${layout.nodes.length} characters`}
              >
                <defs>
                  <marker
                    id="panna-ink-arrow"
                    viewBox="0 0 10 10"
                    refX="8"
                    refY="5"
                    markerWidth="7"
                    markerHeight="7"
                    orient="auto-start-reverse"
                    markerUnits="strokeWidth"
                  >
                    <path d="M 1 1.5 L 8.5 5 L 1 8.5" fill="none" stroke="#1E1A16" strokeOpacity="0.55" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
                  </marker>
                  <marker
                    id="panna-ink-arrow-inferred"
                    viewBox="0 0 10 10"
                    refX="8"
                    refY="5"
                    markerWidth="7"
                    markerHeight="7"
                    orient="auto-start-reverse"
                    markerUnits="strokeWidth"
                  >
                    <path d="M 1 1.5 L 8.5 5 L 1 8.5" fill="none" stroke="#1E1A16" strokeOpacity="0.45" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
                  </marker>
                  <marker
                    id="panna-ink-arrow-focus"
                    viewBox="0 0 10 10"
                    refX="8"
                    refY="5"
                    markerWidth="7"
                    markerHeight="7"
                    orient="auto-start-reverse"
                    markerUnits="strokeWidth"
                  >
                    <path d="M 1 1.5 L 8.5 5 L 1 8.5" fill="none" stroke="#B54230" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
                  </marker>
                </defs>
                {/* Connecting ink lines */}
                <g className="story-map__edges">
                  {layout.edges.map((edge) => {
                    const isConnected =
                      !activeFocusId || edge.from === activeFocusId || edge.to === activeFocusId;
                    const isFocusedEdge = Boolean(activeFocusId) && isConnected;
                    const isInferred = edge.status === 'inferred';
                    const isFresh = freshKeys.has(`edge:${edge.key}`);
                    const displayLabel = isInferred ? `~ ${edge.label}` : edge.label;
                    const edgeTitle = edge.basis || (isInferred ? 'Inferred from reading' : '');
                    const edgeClasses = [
                      'story-map__edge',
                      isInferred ? 'story-map__edge--inferred' : '',
                      activeFocusId
                        ? isConnected
                          ? 'story-map__edge--spotlight'
                          : 'story-map__edge--dim'
                        : '',
                    ]
                      .filter(Boolean)
                      .join(' ');
                    const pathClass = isFresh
                      ? isInferred
                        ? 'story-map__ink-fade'
                        : 'story-map__ink-draw'
                      : undefined;

                    return (
                      <g key={edge.key} className={edgeClasses}>
                        {edgeTitle ? <title>{edgeTitle}</title> : null}
                        <path
                          d={edge.path}
                          fill="none"
                          stroke={isFocusedEdge ? 'var(--panna-vermilion)' : 'var(--panna-ink)'}
                          strokeWidth={isFocusedEdge ? 1.85 : 1.35}
                          strokeLinecap="round"
                          strokeDasharray={isInferred ? '5 4' : undefined}
                          strokeOpacity={
                            isFocusedEdge ? (isInferred ? 0.68 : 0.85) : isInferred ? 0.42 : 0.62
                          }
                          markerEnd={
                            isFocusedEdge
                              ? 'url(#panna-ink-arrow-focus)'
                              : isInferred
                                ? 'url(#panna-ink-arrow-inferred)'
                                : 'url(#panna-ink-arrow)'
                          }
                          pathLength={isFresh && !isInferred ? 1 : undefined}
                          className={pathClass}
                        />
                        <rect
                          x={edge.labelBox.x}
                          y={edge.labelBox.y}
                          width={edge.labelBox.width}
                          height={edge.labelBox.height}
                          rx={4}
                          fill="var(--panna-paper)"
                          fillOpacity={0.94}
                        />
                        <text
                          x={edge.labelX}
                          y={edge.labelY}
                          textAnchor="middle"
                          dominantBaseline="central"
                          fontSize={edge.labelFontSize}
                          fill={
                            isFocusedEdge ? 'var(--panna-vermilion)' : 'var(--panna-muted)'
                          }
                          className="story-map__edge-label"
                        >
                          {displayLabel}
                        </text>
                      </g>
                    );
                  })}
                </g>

                {/* Character circles */}
                <g className="story-map__nodes">
                  {layout.nodes.map((node) => {
                    const isFocused = node.id === activeFocusId;
                    const isDimmed = Boolean(activeFocusId) && !connectedToFocus.has(node.id);
                    const isFresh = freshKeys.has(`node:${node.id}`);
                    const strokeColor = isFocused
                      ? 'var(--panna-vermilion)'
                      : node.uncertain
                        ? 'var(--panna-uncertain-ink)'
                        : 'var(--panna-ink)';

                    return (
                      <g
                        key={node.id}
                        className={
                          isFocused
                            ? 'story-map__node story-map__node--focused'
                            : isDimmed
                              ? 'story-map__node story-map__node--dim'
                              : 'story-map__node'
                        }
                      >
                        {isFocused ? (
                          <circle
                            cx={node.cx}
                            cy={node.cy}
                            r={node.radius + 7}
                            fill="none"
                            stroke="var(--panna-vermilion)"
                            strokeOpacity={0.28}
                            strokeWidth={2}
                          />
                        ) : null}

                        <path
                          d={node.circlePath}
                          fill="var(--panna-paper)"
                          stroke={strokeColor}
                          strokeWidth={isFocused ? 2.2 : 1.55}
                          strokeDasharray={node.uncertain ? '4 4' : undefined}
                          strokeLinejoin="round"
                          pathLength={isFresh ? 1 : undefined}
                          className={isFresh ? 'story-map__ink-draw' : undefined}
                        />

                        {isFocused ? (
                          <path
                            d={node.circlePath}
                            fill="none"
                            stroke="var(--panna-vermilion)"
                            strokeOpacity={0.35}
                            strokeWidth={1}
                            strokeLinejoin="round"
                            transform={`translate(1.6 1.4)`}
                          />
                        ) : null}

                        {node.uncertain ? (
                          <text
                            x={node.cx + node.radius * 0.72}
                            y={node.cy - node.radius * 0.72}
                            textAnchor="middle"
                            dominantBaseline="central"
                            fontSize={13}
                            fontWeight={600}
                            fill="var(--panna-vermilion)"
                            className="story-map__uncertain-mark"
                          >
                            ?
                          </text>
                        ) : null}

                        <text
                          x={node.cx}
                          y={node.labelY}
                          textAnchor="middle"
                          fontSize={node.labelFontSize}
                          fill="var(--panna-ink)"
                          className="story-map__node-label"
                        >
                          {node.labelLines.map((line, index) => (
                            <tspan
                              key={`${node.id}-line-${index}`}
                              x={node.cx}
                              dy={index === 0 ? 0 : node.labelLineHeight}
                            >
                              {line}
                            </tspan>
                          ))}
                        </text>
                      </g>
                    );
                  })}
                </g>
              </svg>
            )}
            {archivedCount > 0 ? (
              <p className="story-map__archived" aria-label="Earlier characters not shown">
                {archivedCount === 1
                  ? 'and 1 earlier figure'
                  : `and ${archivedCount} earlier figures`}
              </p>
            ) : null}
          </section>

          {storyGraph.events.length > 0 ? (
            <aside className="story-map__margin" aria-label="Chronological events">
              <ol className="story-map__events">
                {storyGraph.events.map((eventText, idx) => (
                  <li key={`${idx}-${eventText}`} className="story-map__event">
                    <span className="story-map__event-index" aria-hidden="true">
                      {idx + 1}.
                    </span>
                    <span className="story-map__event-text">{eventText}</span>
                  </li>
                ))}
              </ol>
            </aside>
          ) : null}
        </div>

        <footer className="story-map__footer">
          {focusedNode ? (
            <div className="story-map__spotlight" role="status" aria-live="polite">
              <p className="story-map__spotlight-name">
                {focusedNode.canonicalName}
                {focusedNode.uncertain ? ' ?' : ''}
                {focusedNode.sceneLocation ? (
                  <span className="story-map__spotlight-location">
                    {' · '}
                    {focusedNode.sceneLocation}
                  </span>
                ) : null}
              </p>
              <p className="story-map__spotlight-bio">
                {focusedExplanation || focusedNode.shortBio}
              </p>
            </div>
          ) : storyGraph.summary_lines.length > 0 ? (
            <div className="story-map__summary" aria-label="Story summary">
              {storyGraph.summary_lines.slice(0, 3).map((line, idx) => (
                <p key={`${idx}-${line}`} className="story-map__summary-line">
                  {line}
                </p>
              ))}
            </div>
          ) : null}

          {connectionNotice ? (
            <p className="printed-page__whisper story-map__whisper" role="status" aria-live="polite">
              {connectionNotice}
            </p>
          ) : null}
        </footer>
      </div>
    </main>
  );
}
