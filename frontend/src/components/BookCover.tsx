import type { KeyboardEvent } from 'react';

interface BookCoverProps {
  onOpen: () => void;
  isOpening?: boolean;
}

export function BookCover({ onOpen, isOpening = false }: BookCoverProps) {
  const handleKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      onOpen();
    }
  };

  return (
    <main className={isOpening ? 'book-cover book-cover--opening' : 'book-cover'}>
      <div
        className="book-cover__surface"
        role="button"
        tabIndex={0}
        aria-label="Open Panna and enable microphone listening"
        onClick={onOpen}
        onKeyDown={handleKeyDown}
      >
        <div className="book-cover__frame">
          <span className="book-cover__top-mark" aria-hidden="true" />

          <div className="book-cover__titles">
            <h1 className="book-cover__title-hi" lang="hi">
              पन्ना
            </h1>
            <p className="book-cover__title-en">Panna</p>
            <span className="book-cover__rule" aria-hidden="true" />
            <p className="book-cover__subtitle">
              Read a story aloud in one language and understand it in yours.
            </p>
          </div>

          <p className="book-cover__prompt">Tap to open</p>
        </div>
      </div>
    </main>
  );
}
