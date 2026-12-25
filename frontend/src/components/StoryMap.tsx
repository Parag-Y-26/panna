import { useEffect, useMemo, useState, type KeyboardEvent } from 'react';
import { computeStoryMapLayout } from '../lib/mapLayout';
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

  const layout = useMemo(
    () =>
      computeStoryMapLayout(
        storyGraph.characters,
        storyGraph.relationships,
        isCompact ? { width: 440, height: 640 } : { width: 900, height: 560 }
      ),
    [storyGraph.characters, storyGraph.relationships, isCompact]
  );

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

        <div className="story-map__body" lang={explanationLanguage}>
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
                {/* Connecting ink lines */}
                <g className="story-map__edges">
                  {layout.edges.map((edge) => {
                    const isConnected =
                      !activeFocusId || edge.from === activeFocusId || edge.to === activeFocusId;
                    return (
                      <g
                        key={edge.key}
                        className={
                          activeFocusId
                            ? isConnected
                              ? 'story-map__edge story-map__edge--spotlight'
                              : 'story-map__edge story-map__edge--dim'
                            : 'story-map__edge'
                        }
                      >
                        <path
                          d={edge.path}
                          fill="none"
                          stroke={
                            activeFocusId && isConnected
                              ? 'var(--panna-vermilion)'
                              : 'var(--panna-ink)'
                          }
                          strokeWidth={activeFocusId && isConnected ? 1.85 : 1.35}
                          strokeLinecap="round"
                          strokeOpacity={activeFocusId && isConnected ? 0.85 : 0.62}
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
                            activeFocusId && isConnected
                              ? 'var(--panna-vermilion)'
                              : 'var(--panna-muted)'
                          }
                          className="story-map__edge-label"
                        >
                          {edge.label}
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
                        />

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
