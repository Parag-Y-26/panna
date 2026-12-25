import { useEffect, useMemo, useRef, type KeyboardEvent } from 'react';
import type { DotState, ExplanationLanguage, StoryGraph, TranscriptLine } from '../types/panna';
import { collectCanonicalNames, segmentLineByNames } from '../lib/nameUnderline';

const PREFACE_EXAMPLES_BY_LANGUAGE: Record<ExplanationLanguage, readonly string[]> = {
  'hi-IN': [
    '“अरे, अभी क्या हुआ?”',
    '“तमिल में बताओ”',
    '“ये रवि कौन है?”',
    '“बस, आज के लिए इतना”',
  ],
  'bn-IN': [
    '“এইমাত্র কী হলো?”',
    '“তামিলে বলো”',
    '“এই রবি কে?”',
    '“ব্যস, আজকের মতো”',
  ],
  'gu-IN': [
    '“હમણાં શું થયું?”',
    '“તમિલમાં કહો”',
    '“આ રવિ કોણ છે?”',
    '“બસ, આજ માટે આટલું”',
  ],
  'kn-IN': [
    '“ಈಗ ಏನಾಯಿತು?”',
    '“ತಮಿಳಿನಲ್ಲಿ ಹೇಳಿ”',
    '“ಈ ರವಿ ಯಾರು?”',
    '“ಸಾಕು, ಇಂದಿಗೆ ಇಷ್ಟೇ”',
  ],
  'ml-IN': [
    '“ഇപ്പോൾ എന്താണ് സംഭവിച്ചത്?”',
    '“തമിഴിൽ പറയൂ”',
    '“ഈ രവി ആരാണ്?”',
    '“മതി, ഇന്നത്തേക്ക് ഇത്രമാത്രം”',
  ],
  'mr-IN': [
    '“आत्ता काय झालं?”',
    '“तमिळमध्ये सांग”',
    '“हा रवी कोण आहे?”',
    '“बस, आजसाठी इतकंच”',
  ],
  'od-IN': [
    '“ଏବେ କଣ ହେଲା?”',
    '“ତାମିଲରେ କୁହ”',
    '“ଏହି ରବି କିଏ?”',
    '“ବସ୍, ଆଜି ପାଇଁ ଏତିକି”',
  ],
  'pa-IN': [
    '“ਹੁਣੇ ਕੀ ਹੋਇਆ?”',
    '“ਤਮਿਲ ਵਿੱਚ ਦੱਸੋ”',
    '“ਇਹ ਰਵੀ ਕੌਣ ਹੈ?”',
    '“ਬਸ, ਅੱਜ ਲਈ ਇੰਨਾ ਹੀ”',
  ],
  'ta-IN': [
    '“இப்போது என்ன நடந்தது?”',
    '“தமிழில் சொல்லுங்கள்”',
    '“இந்த ரவி யார்?”',
    '“போதும், இன்றைக்கு இவ்வளவே”',
  ],
  'te-IN': [
    '“ఇప్పుడేం జరిగింది?”',
    '“తమిళంలో చెప్పండి”',
    '“ఈ రవి ఎవరు?”',
    '“చాలు, ఈరోజుకి ఇంతే”',
  ],
  'en-IN': [
    '“Wait, what just happened?”',
    '“Tamil mein batao”',
    '“Yeh Ravi kaun hai?”',
    '“Bas, aaj ke liye itna”',
  ],
};

const PARAGRAPH_PAUSE_MS = 1600;

interface PrintedPageProps {
  finalLines: TranscriptLine[];
  partialText: string;
  dotState: DotState;
  explanationLanguage: ExplanationLanguage;
  connectionNotice: string | null;
  evidenceLineId?: string | null;
  storyGraph?: StoryGraph;
  lockedNameOverrides?: Record<string, string>;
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
  explanationLanguage,
  connectionNotice,
  evidenceLineId = null,
  storyGraph,
  lockedNameOverrides = {},
  onWake,
}: PrintedPageProps) {
  const anchorRef = useRef<HTMLDivElement | null>(null);
  const evidenceRef = useRef<HTMLSpanElement | null>(null);
  const prefaceExamples =
    PREFACE_EXAMPLES_BY_LANGUAGE[explanationLanguage] ?? PREFACE_EXAMPLES_BY_LANGUAGE['en-IN'];
  const isSleeping = dotState === 'sleeping';
  const isSpeaking = dotState === 'speaking';
  const isTappable = isSleeping || isSpeaking;
  const trimmedPartial = partialText.trim();
  const hasSpeech = finalLines.length > 0 || trimmedPartial.length > 0;

  const paragraphs = useMemo(() => groupIntoParagraphs(finalLines), [finalLines]);
  const canonicalNames = useMemo(
    () => (storyGraph ? collectCanonicalNames(storyGraph, lockedNameOverrides) : []),
    [storyGraph, lockedNameOverrides]
  );

  useEffect(() => {
    if (evidenceLineId) {
      evidenceRef.current?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
  }, [evidenceLineId]);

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
      event.stopPropagation();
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
    >
      <div
        className={
          isSleeping
            ? 'printed-page__surface printed-page--sleeping'
            : isSpeaking
              ? 'printed-page__surface printed-page--speaking'
              : 'printed-page__surface'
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
                {prefaceExamples.map((phrase) => (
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
                      const isEvidence = evidenceLineId === line.id;
                      const lineClass =
                        line.status === 'fading'
                          ? 'printed-page__final printed-page__line--fading'
                          : line.status === 'pending'
                            ? 'printed-page__final printed-page__line--pending'
                            : 'printed-page__final';
                      const className = isEvidence
                        ? `${lineClass} printed-page__final--evidence`
                        : lineClass;
                      return (
                        <span
                          key={line.id}
                          ref={isEvidence ? evidenceRef : undefined}
                          className={className}
                        >
                          {lineIndex > 0 ? ' ' : ''}
                          {segmentLineByNames(line.text, canonicalNames).map((segment, segIndex) =>
                            segment.isName ? (
                              <span
                                key={`${line.id}-seg-${segIndex}`}
                                className="printed-page__name"
                              >
                                {segment.text}
                              </span>
                            ) : (
                              <span key={`${line.id}-seg-${segIndex}`}>{segment.text}</span>
                            )
                          )}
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
      </div>
    </main>
  );
}
