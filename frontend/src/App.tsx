import { BookCover } from './components/BookCover';
import { FlyleafSetup } from './components/FlyleafSetup';
import { InkDot } from './components/InkDot';
import { PrintedPage } from './components/PrintedPage';
import { StoryMap } from './components/StoryMap';
import { usePannaMachine } from './hooks/usePannaMachine';

export function App() {
  const {
    view,
    dotState,
    explanationLanguage,
    finalLines,
    partialText,
    storyGraph,
    focusedCharacterId,
    focusedExplanation,
    connectionNotice,
    evidenceLineId,
    lockedNameOverrides,
    companionName,
    openCover,
    handlePageTap,
    onFlyleafConfigured,
    openFlyleaf,
    cancelFlyleaf,
  } = usePannaMachine();

  return (
    <div className="panna-shell">
      {view === 'cover' ? (
        <BookCover
          onOpen={openCover}
          companionName={companionName}
          onEditFlyleaf={openFlyleaf}
        />
      ) : view === 'flyleaf' ? (
        <FlyleafSetup
          initialCompanionName={companionName}
          onConfigured={onFlyleafConfigured}
          onCancel={cancelFlyleaf}
        />
      ) : (
        <>
          <InkDot state={dotState} />
          {view === 'map' ? (
            <StoryMap
              key="story-map"
              storyGraph={storyGraph}
              explanationLanguage={explanationLanguage}
              focusedCharacterId={focusedCharacterId}
              focusedExplanation={focusedExplanation}
              dotState={dotState}
              connectionNotice={connectionNotice}
              onWake={handlePageTap}
            />
          ) : (
            <PrintedPage
              key="printed-page"
              finalLines={finalLines}
              partialText={partialText}
              dotState={dotState}
              explanationLanguage={explanationLanguage}
              connectionNotice={connectionNotice}
              evidenceLineId={evidenceLineId}
              storyGraph={storyGraph}
              lockedNameOverrides={lockedNameOverrides}
              onWake={handlePageTap}
            />
          )}
        </>
      )}
    </div>
  );
}
