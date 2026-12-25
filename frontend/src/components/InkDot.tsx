import type { DotState } from '../types/panna';

interface InkDotProps {
  state: DotState;
}

const STATE_LABELS: Record<DotState, string> = {
  listening: 'Panna is listening',
  thinking: 'Panna is thinking',
  speaking: 'Panna is speaking — tap anywhere to interrupt',
  paused: 'Panna is paused',
  reconnecting: 'Reconnecting to Panna',
  sleeping: 'Panna is sleeping — tap the page to wake',
};

export function InkDot({ state }: InkDotProps) {
  return (
    <span
      className={`ink-dot ink-dot--${state}`}
      role="status"
      aria-live="polite"
      aria-label={STATE_LABELS[state]}
    />
  );
}
