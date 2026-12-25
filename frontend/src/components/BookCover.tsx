import { useRef, type KeyboardEvent } from 'react';

interface BookCoverProps {
  onOpen: () => void;
  isOpening?: boolean;
  companionName?: string;
  onEditFlyleaf?: () => void;
}

export function BookCover({
  onOpen,
  isOpening = false,
  companionName = 'Panna',
  onEditFlyleaf,
}: BookCoverProps) {
  const lastTapRef = useRef(0);

  const handleKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      onOpen();
    }
  };

  const handleTopMarkClick = (event: React.MouseEvent<HTMLSpanElement>) => {
    event.stopPropagation();
    const now = Date.now();
    if (now - lastTapRef.current < 450) {
      lastTapRef.current = 0;
      onEditFlyleaf?.();
      return;
    }
    lastTapRef.current = now;
  };

  return (
    <main className={isOpening ? 'book-cover book-cover--opening' : 'book-cover'}>
      <div
        className="book-cover__surface"
        role="button"
        tabIndex={0}
        aria-label={`Open ${companionName} and enable microphone listening`}
        onClick={onOpen}
        onKeyDown={handleKeyDown}
      >
        <div className="book-cover__frame">
          <span
            className="book-cover__top-mark"
            aria-hidden="true"
            onClick={handleTopMarkClick}
          />

          <div className="book-cover__titles">
            <h1 className="book-cover__title-hi" lang="hi">
              {companionName}
            </h1>
            <p className="book-cover__title-en">{companionName}</p>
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
