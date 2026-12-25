import { useEffect, useMemo, useRef, type KeyboardEvent } from 'react';
import type { DotState, TranscriptLine } from '../types/panna';

const PREFACE_EXAMPLES = [
  '“Wait, what just happened?”',
  '“Tamil mein batao”',
  '“Yeh Ravi kaun hai?”',
  '“Bas, aaj ke liye itna”',
] as const;

const PARAGRAPH_PAUSE_MS = 1600;

interface PrintedPageProps {
  finalLines: TranscriptLine[];
  partialText: string;
  dotState: DotState;
  connectionNotice: string | null;
  onWake: () => void;
}

function groupIntoParagraphs(lines: TranscriptLine[]): TranscriptLine[][] {
  const paragraphs: TranscriptLine[][] = [];
  for (const line of lines) {
    const startNew = paragraphs.length === 0 || line.pauseMs >= PARAGRAPH_PAUSE_MS;
    if (startNew) {
      paragraphs.push([line]);
    } else {
      paragraphs[paragraphs.length - 1].push(line);
    }
  }
  return paragraphs;
}

export function PrintedPage({
  finalLines,
  partialText,
  dotState,
  connectionNotice,
  onWake,
}: PrintedPageProps) {
  const anchorRef = useRef<HTMLDivElement | null>(null);
  const isSleeping = dotState === 'sleeping';
  const isSpeaking = dotState === 'speaking';
  const isTappable = isSleeping || isSpeaking;
  const trimmedPartial = partialText.trim();
  const hasSpeech = finalLines.length > 0 || trimmedPartial.length > 0;

  const paragraphs = useMemo(() => groupIntoParagraphs(finalLines), [finalLines]);

  useEffect(() => {
    if (!hasSpeech) {
      return;
    }
    const distanceFromBottom =
      document.documentElement.scrollHeight - (window.scrollY + window.innerHeight);
    if (distanceFromBottom < 180) {
      anchorRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
    }
  }, [finalLines.length, trimmedPartial, hasSpeech]);

  const handleClick = () => {
    if (isTappable) {
      onWake();
    }
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    if (isTappable && (event.key === 'Enter' || event.key === ' ')) {
      event.preventDefault();
      onWake();
    }
  };

  return (
    <main
      className={
        isSleeping
          ? 'printed-page printed-page--sleeping'
          : isSpeaking
            ? 'printed-page printed-page--speaking'
            : 'printed-page'
      }
      role={isTappable ? 'button' : undefined}
      tabIndex={isTappable ? 0 : undefined}
      aria-label={
        isSleeping
          ? 'Tap page to wake Panna and resume listening'
          : isSpeaking
            ? 'Tap anywhere to interrupt Panna and return to reading'
            : 'Printed reading page'
      }
      onClick={handleClick}
      onKeyDown={handleKeyDown}
    >
      <div className="printed-page__column">
        {!hasSpeech ? (
          <section className="printed-page__preface" aria-label="Example voice phrases">
            <p className="printed-page__preface-intro">
              Begin reading aloud. When you wish to pause or ask, simply speak.
            </p>
            <div className="printed-page__preface-rule" aria-hidden="true" />
            <ul className="printed-page__examples">
              {PREFACE_EXAMPLES.map((phrase) => (
                <li key={phrase} className="printed-page__example">
                  {phrase}
                </li>
              ))}
            </ul>
          </section>
        ) : (
          <article className="printed-page__prose" aria-live="polite">
            {paragraphs.map((group, groupIndex) => {
              const isLastParagraph = groupIndex === paragraphs.length - 1;
              return (
                <p key={group[0].id} className="printed-page__paragraph">
                  {group.map((line, lineIndex) => {
                    const lineClass =
                      line.status === 'fading'
                        ? 'printed-page__final printed-page__line--fading'
                        : line.status === 'pending'
                          ? 'printed-page__final printed-page__line--pending'
                          : 'printed-page__final';
                    return (
                      <span key={line.id} className={lineClass}>
                        {lineIndex > 0 ? ' ' : ''}
                        {line.text}
                      </span>
                    );
                  })}
                  {isLastParagraph && trimmedPartial.length > 0 ? (
                    <span className="printed-page__partial">{` ${trimmedPartial}`}</span>
                  ) : null}
                </p>
              );
            })}
            {paragraphs.length === 0 && trimmedPartial.length > 0 ? (
              <p className="printed-page__paragraph">
                <span className="printed-page__partial">{trimmedPartial}</span>
              </p>
            ) : null}
          </article>
        )}
      </div>

      {connectionNotice ? (
        <p className="printed-page__whisper" role="status" aria-live="polite">
          {connectionNotice}
        </p>
      ) : null}

      <div ref={anchorRef} className="printed-page__anchor" aria-hidden="true" />
    </main>
  );
}
