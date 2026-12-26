import type { KeyboardEvent } from 'react';
import { toHtmlLang } from '../lib/languageCodes';
import type { DotState, ExplanationLanguage, PageRecord } from '../types/panna';

const INDEX_TITLES: Record<ExplanationLanguage, string> = {
  'hi-IN': 'विषय-सूची',
  'bn-IN': 'সূচিপত্র',
  'gu-IN': 'અનુક્રમણિકા',
  'kn-IN': 'ಪರಿವಿಡಿ',
  'ml-IN': 'ഉള്ളടക്കം',
  'mr-IN': 'अनुक्रमणिका',
  'od-IN': 'ସୂଚୀପତ୍ର',
  'pa-IN': 'ਵਿਸ਼ਾ-ਸੂਚੀ',
  'ta-IN': 'பொருளடக்கம்',
  'te-IN': 'విషయసూచిక',
  'en-IN': 'Index',
};

const BLANK_PAGE_LABEL: Record<ExplanationLanguage, string> = {
  'hi-IN': 'खाली पृष्ठ',
  'bn-IN': 'খালি পাতা',
  'gu-IN': 'ખાલી પૃષ્ઠ',
  'kn-IN': 'ಖಾಲಿ ಪುಟ',
  'ml-IN': 'ശൂന്യമായ പേജ്',
  'mr-IN': 'रिकामे पान',
  'od-IN': 'ଖାଲି ପୃଷ୍ଠା',
  'pa-IN': 'ਖਾਲੀ ਸਫ਼ਾ',
  'ta-IN': 'காலிப் பக்கம்',
  'te-IN': 'ఖాళీ పేజీ',
  'en-IN': 'Blank page',
};

const NEW_PAGE_LABEL: Record<ExplanationLanguage, string> = {
  'hi-IN': 'नया पृष्ठ',
  'bn-IN': 'নতুন পাতা',
  'gu-IN': 'નવું પૃષ્ઠ',
  'kn-IN': 'ಹೊಸ ಪುಟ',
  'ml-IN': 'പുതിയ പേജ്',
  'mr-IN': 'नवीन पान',
  'od-IN': 'ନୂଆ ପୃଷ୍ଠା',
  'pa-IN': 'ਨਵਾਂ ਸਫ਼ਾ',
  'ta-IN': 'புதிய பக்கம்',
  'te-IN': 'కొత్త పేజీ',
  'en-IN': 'New page',
};

const RETURN_LABEL: Record<ExplanationLanguage, string> = {
  'hi-IN': 'सक्रिय पृष्ठ पर लौटें',
  'bn-IN': 'সক্রিয় পাতায় ফিরুন',
  'gu-IN': 'સક્રિય પૃષ્ઠ પર પાછા જાઓ',
  'kn-IN': 'ಸಕ್ರಿಯ ಪುಟಕ್ಕೆ ಹಿಂತಿರುಗಿ',
  'ml-IN': 'സജീവ പേജിലേക്ക് മടങ്ങുക',
  'mr-IN': 'सक्रिय पानावर परत जा',
  'od-IN': 'ସକ୍ରିୟ ପୃଷ୍ଠାକୁ ଫେରନ୍ତୁ',
  'pa-IN': 'ਸਰਗਰਮ ਸਫ਼ੇ ’ਤੇ ਵਾਪਸ ਜਾਓ',
  'ta-IN': 'செயலில் உள்ள பக்கத்திற்குத் திரும்பு',
  'te-IN': 'క్రియాశీల పేజీకి తిరిగి వెళ్ళండి',
  'en-IN': 'Return to active page',
};

const LINE_COUNT_LABEL: Record<ExplanationLanguage, (count: number) => string> = {
  'hi-IN': (count) => `${count} पंक्तियाँ`,
  'bn-IN': (count) => `${count} লাইন`,
  'gu-IN': (count) => `${count} લીટીઓ`,
  'kn-IN': (count) => `${count} ಸಾಲುಗಳು`,
  'ml-IN': (count) => `${count} വരികൾ`,
  'mr-IN': (count) => `${count} ओळी`,
  'od-IN': (count) => `${count} ଧାଡ଼ି`,
  'pa-IN': (count) => `${count} ਲਾਈਨਾਂ`,
  'ta-IN': (count) => `${count} வரிகள்`,
  'te-IN': (count) => `${count} పంక్తులు`,
  'en-IN': (count) => `${count} ${count === 1 ? 'line' : 'lines'}`,
};

const RETURN_HINT: Record<ExplanationLanguage, string> = {
  'hi-IN': 'पढ़ने के लिए पृष्ठ छुएँ',
  'bn-IN': 'পড়তে পাতায় টোকা দিন',
  'gu-IN': 'વાંચવા માટે પૃષ્ઠને સ્પર્શ કરો',
  'kn-IN': 'ಓದಲು ಪುಟವನ್ನು ಸ್ಪರ್ಶಿಸಿ',
  'ml-IN': 'വായിക്കാൻ പേജിൽ തൊടുക',
  'mr-IN': 'वाचण्यासाठी पानाला स्पर्श करा',
  'od-IN': 'ପଢ଼ିବା ପାଇଁ ପୃଷ୍ଠାକୁ ସ୍ପର୍ଶ କରନ୍ତୁ',
  'pa-IN': 'ਪੜ੍ਹਨ ਲਈ ਸਫ਼ੇ ਨੂੰ ਛੂਹੋ',
  'ta-IN': 'படிக்கப் பக்கத்தைத் தொடவும்',
  'te-IN': 'చదవడానికి పేజీని తాకండి',
  'en-IN': 'Tap a page to open it',
};

interface PageIndexProps {
  pages: PageRecord[];
  activePageId: string;
  explanationLanguage: ExplanationLanguage;
  dotState: DotState;
  connectionNotice: string | null;
  onSelectPage: (pageId: string) => void;
  onCreatePage: () => void;
  onReturnToActive: () => void;
  onWake: () => void;
}

function formatTimestamp(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return '';
  }
  return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

export function PageIndex({
  pages,
  activePageId,
  explanationLanguage,
  dotState,
  connectionNotice,
  onSelectPage,
  onCreatePage,
  onReturnToActive,
  onWake,
}: PageIndexProps) {
  const isSleeping = dotState === 'sleeping';
  const isSpeaking = dotState === 'speaking';
  const isListening = dotState === 'listening';
  const isTappable = isSleeping || isSpeaking || isListening;
  const title = INDEX_TITLES[explanationLanguage] ?? 'Index';
  const blankLabel = BLANK_PAGE_LABEL[explanationLanguage] ?? BLANK_PAGE_LABEL['en-IN'];
  const newPageLabel = NEW_PAGE_LABEL[explanationLanguage] ?? NEW_PAGE_LABEL['en-IN'];
  const returnLabel = RETURN_LABEL[explanationLanguage] ?? RETURN_LABEL['en-IN'];
  const lineCountLabel = LINE_COUNT_LABEL[explanationLanguage] ?? LINE_COUNT_LABEL['en-IN'];
  const returnHint = RETURN_HINT[explanationLanguage] ?? RETURN_HINT['en-IN'];

  const handleBackgroundClick = () => {
    if (isTappable) {
      onWake();
    }
  };

  const handleBackgroundKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    if (isTappable && (event.key === 'Enter' || event.key === ' ')) {
      event.preventDefault();
      onWake();
    }
  };

  return (
    <main
      className={
        isSleeping
          ? 'book-index book-index--sleeping'
          : isSpeaking
            ? 'book-index book-index--speaking'
            : 'book-index'
      }
      aria-label="Book index"
      tabIndex={isTappable ? 0 : undefined}
      onClick={handleBackgroundClick}
      onKeyDown={handleBackgroundKeyDown}
    >
      <div className="book-index__surface">
        <header className="book-index__heading">
          <span className="book-index__title">{title}</span>
        </header>

        <div className="book-index__body" lang={toHtmlLang(explanationLanguage)}>
          <ol className="book-index__list">
            {pages.map((page) => {
              const isActive = page.id === activePageId;
              const snippet = page.title.trim() || blankLabel;
              const lineCount = page.lines.length;
              const timestamp = formatTimestamp(page.updatedAt);
              return (
                <li key={page.id} className="book-index__item">
                  <div
                    className={
                      isActive
                        ? 'book-index__entry book-index__entry--active'
                        : 'book-index__entry'
                    }
                    role="button"
                    tabIndex={0}
                    aria-label={`Open page ${page.pageNumber}: ${snippet}`}
                    aria-current={isActive ? 'page' : undefined}
                    onClick={(event) => {
                      event.stopPropagation();
                      onSelectPage(page.id);
                    }}
                    onKeyDown={(event) => {
                      if (event.key === 'Enter' || event.key === ' ') {
                        event.preventDefault();
                        event.stopPropagation();
                        onSelectPage(page.id);
                      }
                    }}
                  >
                    <span className="book-index__entry-number" aria-hidden="true">
                      {page.pageNumber}
                    </span>
                    <span className="book-index__entry-main">
                      <span className="book-index__entry-text">{snippet}</span>
                      <span className="book-index__entry-meta">
                        {lineCountLabel(lineCount)}
                        {timestamp ? ` · ${timestamp}` : ''}
                      </span>
                    </span>
                  </div>
                </li>
              );
            })}
          </ol>

          <div className="book-index__actions">
            <span
              className="book-index__action"
              role="button"
              tabIndex={0}
              onClick={(event) => {
                event.stopPropagation();
                onCreatePage();
              }}
              onKeyDown={(event) => {
                if (event.key === 'Enter' || event.key === ' ') {
                  event.preventDefault();
                  event.stopPropagation();
                  onCreatePage();
                }
              }}
            >
              {newPageLabel}
            </span>
            <span
              className="book-index__action"
              role="button"
              tabIndex={0}
              onClick={(event) => {
                event.stopPropagation();
                onReturnToActive();
              }}
              onKeyDown={(event) => {
                if (event.key === 'Enter' || event.key === ' ') {
                  event.preventDefault();
                  event.stopPropagation();
                  onReturnToActive();
                }
              }}
            >
              {returnLabel}
            </span>
          </div>
        </div>

        {connectionNotice ? (
          <p className="book-index__whisper" role="status" aria-live="polite">
            {connectionNotice}
          </p>
        ) : null}

        <p className="book-index__hint">{returnHint}</p>
      </div>
    </main>
  );
}
