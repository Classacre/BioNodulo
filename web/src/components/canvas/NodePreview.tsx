// What the last run left, at the bottom of a step: one result in a frame, a
// picture before the first rows of a table and those before the first lines of
// another text, and two arrows through all of them. What a person opened there
// comes first instead, also after the next run (resultChoice.ts). A web page is
// never drawn here: a button opens it. Only the LATEST run of the step may
// supply a result, so a running or failed rerun cannot be mistaken for evidence
// produced by an earlier successful run; one from before the last change to the
// workflow says so, and so does one that cannot be compared with it.
// Only the start of a file is read, and only for a step in sight. A picture and
// a table have their room before they are there, so that the steps below do not
// move when they come.
import { memo, useEffect, useMemo, useRef, useState, type MouseEvent, type ReactNode } from 'react';
import { useAtomValue } from 'jotai';
import { useTranslation } from 'react-i18next';
import { isTooLarge } from '../../features/cloudRuns/cloudResults';
import { useCopied } from '../../features/runFeedback/NodeRunResult';
import { firstShown, resultChoiceAtom, type ResultChoice } from '../../features/runFeedback/resultChoice';
import { useResultRead, type ResultReading } from '../../features/runFeedback/resultReads';
import { fileName } from '../../features/runFeedback/runResults';
import {
  pageOnStep, shownOnStep, useResultsAge, useStepResults, type ShownResult, type StepResult, type StepResults,
} from '../../features/runFeedback/stepResults';
import { formatBytes } from '../../utils/formatBytes';
import { isHeadPage } from '../../utils/nodePreview';
import Icon from '../ui/Icon';
import { canvasLowDetailAtom } from './ZoomLod';
import '../../i18n/locales/en-surfaces/canvas';
import '../../i18n/locales/en-surfaces/runFeedback';

type HeadView = typeof import('./previewStart')['PreviewHeadView'];

/** The part that draws rows and lines. It is there once the first start of a file is read, which needs it too. */
let headView: HeadView | null = null;

/** Draws rows and lines; null while the part is on its way. */
function useHeadView(wanted: boolean): HeadView | null {
  const [view, setView] = useState<{ View: HeadView } | null>(headView && { View: headView });
  const missing = wanted && !view;
  useEffect(() => {
    if (!missing) return undefined;
    let cancelled = false;
    import('./previewStart').then(({ PreviewHeadView }) => {
      headView = PreviewHeadView;
      if (!cancelled) setView({ View: PreviewHeadView });
    }).catch(() => undefined);
    return () => { cancelled = true; };
  }, [missing]);
  return view?.View ?? null;
}

interface FrameProps {
  result: StepResult;
  name: string;
  stale: boolean;
  unchecked: boolean;
  /** Undefined where there is nothing to fold: the bar is all there is. */
  collapsed?: boolean;
  onCollapse?: (collapsed: boolean) => void;
  onOpen: () => void;
  /** It is the only file of the step, which has no row with its path then. */
  alone: boolean;
  frameRef?: { current: HTMLDivElement | null };
  /** Two arrows, where the step left several results. */
  pager?: ReactNode;
  children?: ReactNode;
}

/** The bar with the name, what it says of its age, and what it frames. */
function PreviewFrame({ result, name, stale, unchecked, collapsed, onCollapse, onOpen, alone, frameRef, pager, children }: FrameProps) {
  const { t } = useTranslation();
  const { path, kind, cloud } = result;
  return (
    <div
      ref={frameRef} className="bio-node-preview nodrag" data-preview-kind={kind} data-stale={stale || undefined} data-unchecked={unchecked || undefined}
      // A double click names a step anew or enters it. Here it is a click on a result, twice.
      onDoubleClick={event => event.stopPropagation()}
    >
      <div className="bio-node-preview-bar">
        {collapsed === undefined ? <span className="bio-node-preview-name" title={path}>{name}</span> : (
          <button
            type="button"
            className="bio-node-preview-toggle nodrag"
            onClick={() => onCollapse?.(!collapsed)}
            title={collapsed ? t('canvas.previewExpand') : t('canvas.previewCollapse')}
            aria-expanded={!collapsed}
          >
            <span aria-hidden className={`bio-node-preview-chevron ${collapsed ? 'collapsed' : ''}`}>▾</span>
            <span className="bio-node-preview-name" title={path}>{name}</span>
          </button>
        )}
        {stale && <span className="bio-node-preview-stale" title={t('runFeedback.staleTitle')}>{t('runFeedback.staleTag')}</span>}
        {unchecked && <span className="bio-node-preview-stale" title={t('runFeedback.uncheckedTitle')}>{t('runFeedback.uncheckedTag')}</span>}
        {alone && !cloud && <CopyPath path={path} />}
        <button
          type="button"
          className="bio-node-preview-open nodrag"
          title={t('canvas.previewOpen', { name })}
          aria-label={t('canvas.previewOpen', { name })}
          onClick={onOpen}
        >
          <Icon name="maximize" size={11} />
        </button>
      </div>
      {/* Above what it goes through: a picture, a table and folded lines differ in height, and the arrows stay under the pointer. */}
      {pager}
      {/* Stays while its content changes: what is awaited in it is not awaited anew with every arrow (canvas.css). */}
      <div className="bio-node-preview-body">{children}</div>
    </div>
  );
}

/** Copies where the file lies on this computer. */
function CopyPath({ path }: { path: string }) {
  const { t } = useTranslation();
  const [copied, copy] = useCopied();
  const label = t('runFeedback.copyPath', { path });
  return (
    <button
      type="button" className="bio-node-preview-open bio-node-preview-copy nodrag" aria-label={label} title={copied ? t('runFeedback.copied') : label}
      onClick={() => copy(path, path)}
    >
      <Icon name={copied ? 'check' : 'copy'} size={11} />
    </button>
  );
}

/**
 * Which of several results stands there: the one chosen on this step, until the
 * person goes on. To look is not to choose: another run, or a choice, ends it.
 */
function useResultAt(results: readonly ShownResult[], runId: string, choice: ResultChoice | null): [number, (at: number) => void] {
  const [looked, setLooked] = useState<{ runId: string; choice: ResultChoice | null; key: string } | null>(null);
  const at = looked?.runId === runId && looked.choice === choice ? results.findIndex(({ key }) => key === looked.key) : -1;
  return [
    at >= 0 ? at : firstShown(results, choice),
    next => setLooked({ runId, choice, key: results[(next + results.length) % results.length].key }),
  ];
}

/** "1 of 3" between two arrows, over the results of a step that left several. */
function ResultPager({ at, count, onGo }: { at: number; count: number; onGo: (at: number) => void }) {
  const { t } = useTranslation();
  const arrow = (to: number, icon: string, label: string) => (
    <button type="button" className="bio-node-preview-open nodrag" aria-label={label} title={label} onClick={() => onGo(to)}>
      <Icon name={icon} size={12} />
    </button>
  );
  return (
    <div className="bio-node-preview-pager">
      {arrow(at - 1, 'chevronLeft', t('canvas.resultEarlier'))}
      <span aria-live="polite">{t('canvas.resultPlace', { number: at + 1, count })}</span>
      {arrow(at + 1, 'chevronRight', t('canvas.resultLater'))}
    </div>
  );
}

/** A sentence in the place of a result, with what can be done about it. */
function Instead({ text, reason, action, onAct }: { text: string; reason?: string; action?: string; onAct?: () => void }) {
  return (
    <>
      <span className="bio-node-preview-note" title={reason || undefined}>{text}</span>
      {action && <button type="button" className="bio-node-preview-chip nodrag" onClick={onAct}>{action}</button>}
    </>
  );
}

/** A click opens; the second one of a double click does not open it again. */
const onClick = (open: () => void) => (event: MouseEvent) => { if (event.detail < 2) open(); };

/** A picture of this computer that did not come is asked for again by itself: a run that ends still writes into its pictures. */
const PICTURE_TRIES = 3;
const PICTURE_WAIT_MS = 1000;

/** The picture at `src`, or a line when it is none that can be drawn. Give it a key per address. `onAgain` fetches anew one that is here as bytes. */
function Picture({ src, name, onOpen, onAgain }: { src: string; name: string; onOpen: () => void; onAgain?: () => void }) {
  const { t } = useTranslation();
  const [failed, setFailed] = useState(false);
  const tries = useRef(0);
  const waits = failed && !onAgain && tries.current < PICTURE_TRIES;
  useEffect(() => {
    if (!waits) return undefined;
    const timer = setTimeout(() => setFailed(false), PICTURE_WAIT_MS);
    return () => clearTimeout(timer);
  }, [waits]);
  if (waits) return <span className="bio-node-preview-note">{t('common.loading')}</span>;
  if (failed) {
    return (
      <Instead text={t('canvas.pictureFailed')} action={t('common.retry')}
        onAct={() => { setFailed(false); onAgain?.(); }} />
    );
  }
  return <img className="bio-node-preview-img nodrag" src={src} alt={name} decoding="async" onClick={onClick(onOpen)}
    onError={() => { tries.current += 1; setFailed(true); }} />;
}

/** Whether the element is on the canvas in sight, or nearly, and large enough to see something on it. */
function useNearSight(ref: { current: HTMLElement | null }): boolean {
  const lowDetail = useAtomValue(canvasLowDetailAtom);
  const [near, setNear] = useState(false);
  useEffect(() => {
    if (!ref.current) return undefined;
    // Without the observer nobody can tell: then all of them come, two at a time.
    if (typeof IntersectionObserver === 'undefined') {
      setNear(true);
      return undefined;
    }
    const observer = new IntersectionObserver(
      entries => setNear(entries[entries.length - 1].isIntersecting),
      { root: ref.current.closest('.react-flow'), rootMargin: '300px' },
    );
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, [ref]);
  return near && !lowDetail;
}

/** In the frame of a picture: it, or why it is not there. One of this computer is read by the browser once somebody can see it. */
function PictureOf({ result, name, inSight, reading, onOpen }: {
  result: ShownResult; name: string; inSight: boolean; reading: ResultReading; onOpen: () => void;
}) {
  const { t, i18n } = useTranslation();
  const { src, size } = result;
  const [seen, setSeen] = useState(inSight);
  if (inSight && !seen) setSeen(true);
  const { read, again } = reading;
  const tooLarge = read?.tooLarge || (result.cloud && isTooLarge(result.cloud));
  const address = src ? (seen ? src : undefined) : read?.url;
  return (
    <div className="bio-node-preview-picture">
      {tooLarge ? (
        <Instead text={t('canvas.pictureTooLarge', { size: formatBytes(size ?? 0, t, i18n.language) })} action={t('common.open')} onAct={onOpen} />
      ) : address ? <Picture key={address} src={address} name={name} onOpen={onOpen} onAgain={src ? undefined : again} />
        : read ? <Instead text={t('canvas.pictureFailed')} reason={read.failed} action={t('common.retry')} onAct={again} />
          : <span className="bio-node-preview-note">{t('common.loading')}</span>}
    </div>
  );
}

/** The first rows or lines, a page that is none of the engine's own as a button, or why there is nothing. */
function StartOf({ result, reading, onOpen }: { result: ShownResult; reading: ResultReading; onOpen: () => void }) {
  const { t } = useTranslation();
  const { read, again } = reading;
  const View = useHeadView(read?.head !== undefined);
  if (read?.page) return <PageButton onOpen={onOpen} />;
  const shown = read?.head && View;
  return (
    <div
      className="bio-node-preview-start" data-waits={shown ? undefined : ''} data-rows={result.kind === 'table' || undefined}
      onClick={shown ? onClick(onOpen) : undefined}
    >
      {shown ? <View head={read.head!} />
        : read?.empty ? <Instead text={t('canvas.previewEmpty')} />
          : read?.failed !== undefined ? <Instead text={t('canvas.previewLoadFailed')} reason={read.failed} action={t('common.retry')} onAct={again} />
            : <span className="bio-node-preview-note">{t('common.loading')}</span>}
    </div>
  );
}

function PageButton({ onOpen }: { onOpen: () => void }) {
  const { t } = useTranslation();
  return <button type="button" className="bio-node-preview-chip nodrag" onClick={onClick(onOpen)}>{t('canvas.openReport')}</button>;
}

/** Lines are folded, as raw data makes a step twice as tall, but not those a Text Preview was asked for, nor what the person chose here. */
const foldedAtFirst = ({ kind, path, standIn }: ShownResult, chosen: boolean) => kind === 'text' && !chosen && (!isHeadPage(path) || standIn === true);

function ShownResults({ nodeId, found, shown, stale, unchecked }: {
  nodeId: string; found: StepResults; shown: ShownResult[]; stale: boolean; unchecked: boolean;
}) {
  const choice = useAtomValue(useMemo(() => resultChoiceAtom(nodeId), [nodeId]));
  const [at, goTo] = useResultAt(shown, found.runId, choice);
  const result = shown[at];
  // Kept while the page is open, for pictures, tables and lines each, and not stored.
  const [folds, setFolds] = useState<Partial<Record<ShownResult['kind'], boolean>>>({});
  const collapsed = folds[result.kind] ?? foldedAtFirst(result, choice?.kind === 'text' && at === firstShown(shown, choice));

  const frame = useRef<HTMLDivElement>(null);
  const inSight = useNearSight(frame);
  const reading = useResultRead(result.source);
  const { read, want } = reading;
  // A page the engine made is called after the file it was made from, which is in the page.
  const wanted = inSight && !read && (!collapsed || isHeadPage(result.path)) && !(result.cloud && result.kind === 'image' && isTooLarge(result.cloud));
  useEffect(() => (wanted ? want() : undefined), [wanted, want]);

  const title = isHeadPage(result.path) ? read?.head?.title : undefined;
  const name = title || fileName(result.path);
  const open = () => result.open(title);
  return (
    <PreviewFrame
      frameRef={frame} result={result} name={name} stale={stale} unchecked={unchecked} onOpen={open} alone={found.results.length === 1}
      pager={shown.length > 1 && <ResultPager at={at} count={shown.length} onGo={goTo} />}
      {...(!read?.nameOnly && { collapsed, onCollapse: (next: boolean) => setFolds({ ...folds, [result.kind]: next }) })}
    >
      {!collapsed && !read?.nameOnly && (result.kind === 'image'
        ? <PictureOf key={result.key} result={result} name={name} inSight={inSight} reading={reading} onOpen={open} />
        : <StartOf result={result} reading={reading} onOpen={open} />)}
    </PreviewFrame>
  );
}

function NodeResultFrame({ nodeId, found }: { nodeId: string; found: StepResults }) {
  const { stale, unchecked } = useResultsAge(nodeId, found.place, found.runId);
  const shown = useMemo(() => shownOnStep(found), [found]);
  if (shown.length > 0) return <ShownResults nodeId={nodeId} found={found} shown={shown} stale={stale} unchecked={unchecked} />;
  const page = pageOnStep(found);
  if (!page) return null;
  return (
    <PreviewFrame result={page} name={fileName(page.path)} stale={stale} unchecked={unchecked} onOpen={page.open} alone={found.results.length === 1}>
      <PageButton onOpen={page.open} />
    </PreviewFrame>
  );
}

function NodePreview({ nodeId }: { nodeId: string }) {
  const found = useStepResults(nodeId);
  return found && <NodeResultFrame nodeId={nodeId} found={found} />;
}

export default memo(NodePreview);
