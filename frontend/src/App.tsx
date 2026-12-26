import { BookCover } from './components/BookCover';
import { FlyleafSetup } from './components/FlyleafSetup';
import { InkDot } from './components/InkDot';
import { PageIndex } from './components/PageIndex';
import { PrintedPage } from './components/PrintedPage';
import { StoryMap } from './components/StoryMap';
import { usePannaMachine } from './hooks/usePannaMachine';

export function App() {
  const {
    view,
    dotState,
    explanationLanguage,
    finalLines,
    pages,
    activePageId,
    partialText,
    storyGraph,
    focusedCharacterId,
    focusedExplanation,
    connectionNotice,
    evidenceLineId,
    wordNote,
    lockedNameOverrides,
    companionName,
    openCover,
    handlePageTap,
    onFlyleafConfigured,
    openFlyleaf,
    cancelFlyleaf,
    selectPage,
    createPage,
  } = usePannaMachine();

  const activePage = pages.find((page) => page.id === activePageId) ?? pages[0];
  const activePageNumber = activePage?.pageNumber ?? 1;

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
          ) : view === 'index' ? (
            <PageIndex
              key="page-index"
              pages={pages}
              activePageId={activePageId}
              explanationLanguage={explanationLanguage}
              dotState={dotState}
              connectionNotice={connectionNotice}
              onSelectPage={selectPage}
              onCreatePage={createPage}
              onReturnToActive={() => selectPage(activePageId)}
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
              wordNote={wordNote}
              storyGraph={storyGraph}
              lockedNameOverrides={lockedNameOverrides}
              pageNumber={activePageNumber}
              onWake={handlePageTap}
            />
          )}
        </>
      )}
    </div>
  );
}
