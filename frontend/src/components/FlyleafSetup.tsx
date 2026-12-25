import { useState, type KeyboardEvent } from 'react';

interface FlyleafSetupProps {
  initialCompanionName: string;
  onConfigured: (companionName: string) => void;
  onCancel?: () => void;
}

interface ConfigureError {
  code?: string;
  message?: string;
}

export function FlyleafSetup({
  initialCompanionName,
  onConfigured,
  onCancel,
}: FlyleafSetupProps) {
  const [companionName, setCompanionName] = useState(initialCompanionName || 'Panna');
  const [apiKey, setApiKey] = useState('');
  const [whisper, setWhisper] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const submit = async () => {
    if (submitting) {
      return;
    }
    const trimmedKey = apiKey.trim();
    if (!trimmedKey) {
      setWhisper('Please enter your Sarvam API key to turn the page.');
      return;
    }
    setSubmitting(true);
    setWhisper(null);
    try {
      const response = await fetch('/api/session/configure', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ api_key: trimmedKey }),
      });
      if (!response.ok) {
        let message = 'Could not verify that key just now — please try again.';
        try {
          const body: unknown = await response.json();
          const detail = (body as { detail?: ConfigureError })?.detail;
          if (detail?.message) {
            message = detail.message;
          }
        } catch {
          // Ignore non-JSON error bodies.
        }
        setWhisper(message);
        return;
      }
      const cleanedName = companionName.trim().slice(0, 32) || 'Panna';
      onConfigured(cleanedName);
    } catch {
      setWhisper('Could not reach the server — please try again in a moment.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    if (event.key === 'Enter') {
      event.preventDefault();
      void submit();
    }
  };

  const handleCueKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      event.stopPropagation();
      void submit();
    }
  };

  return (
    <main className="flyleaf">
      <div className="flyleaf__column" onKeyDown={handleKeyDown}>
        <p className="flyleaf__eyebrow">Ex Libris</p>
        <h1 className="flyleaf__title">This book is yours</h1>
        <p className="flyleaf__intro">
          Name your reading companion and add your own Sarvam API key. Your key is kept only in a
          private, encrypted cookie on this device — never in browser storage.
        </p>

        <label className="flyleaf__field">
          <span className="flyleaf__label">What would you like to call this book?</span>
          <input
            className="flyleaf__input"
            type="text"
            value={companionName}
            maxLength={32}
            spellCheck={false}
            autoComplete="off"
            onChange={(event) => setCompanionName(event.target.value)}
            aria-label="Companion name"
          />
        </label>

        <label className="flyleaf__field">
          <span className="flyleaf__label">Your Sarvam API key</span>
          <input
            className="flyleaf__input"
            type="password"
            value={apiKey}
            autoComplete="off"
            spellCheck={false}
            onChange={(event) => setApiKey(event.target.value)}
            aria-label="Sarvam API key"
          />
        </label>

        <p className="flyleaf__whisper" role="status" aria-live="polite">
          {whisper ?? (
            <>
              Get a key from the{' '}
              <a
                className="flyleaf__link"
                href="https://dashboard.sarvam.ai"
                target="_blank"
                rel="noopener noreferrer"
              >
                Sarvam Dashboard
              </a>
              .
            </>
          )}
        </p>

        <div
          className="flyleaf__cue"
          role="button"
          tabIndex={0}
          aria-label="Turn the page and save your key"
          onClick={() => void submit()}
          onKeyDown={handleCueKeyDown}
        >
          {submitting ? 'Turning…' : 'Turn the page'}
        </div>

        {onCancel ? (
          <div
            className="flyleaf__cancel"
            role="button"
            tabIndex={0}
            aria-label="Return to the cover"
            onClick={onCancel}
            onKeyDown={(event) => {
              if (event.key === 'Enter' || event.key === ' ') {
                event.preventDefault();
                onCancel();
              }
            }}
          >
            Back to the cover
          </div>
        ) : null}
      </div>
    </main>
  );
}
