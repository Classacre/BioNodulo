// A node's or a group frame's title, renamed where it is drawn: a
// double-click on it, F2, the toolbar's or the menu's Rename turn it into a
// field with the whole title selected. Enter or leaving the field keeps the
// new title, Escape keeps the old one, and an empty title brings back the
// default one. Which title is being edited is one atom; each title reads only
// whether it is the one, so starting an edit re-renders two titles at most.
import '../../styles/ux/selection.css';
import { useLayoutEffect, useMemo, useRef, type KeyboardEvent } from 'react';
import { atom, getDefaultStore, useAtomValue } from 'jotai';
import { selectAtom } from 'jotai/utils';
import { useTranslation } from 'react-i18next';

const editingTitleAtom = atom<string | null>(null);

/** Turn the title of node (or group frame) `nodeId` into a field. */
export function startTitleEdit(nodeId: string): void {
  getDefaultStore().set(editingTitleAtom, nodeId);
}

function stopTitleEdit(nodeId: string): void {
  const store = getDefaultStore();
  if (store.get(editingTitleAtom) === nodeId) store.set(editingTitleAtom, null);
}

interface InlineTitleProps {
  nodeId: string;
  title: string;
  className: string;
  /** The canvas tooltip describes this title (data-node-title), so it has no native one. */
  canvasTooltip?: boolean;
  /** The new title, trimmed; '' asks for the default title. Called only when it changed. */
  onCommit: (title: string) => void;
}

function TitleField({ nodeId, title, onCommit }: Omit<InlineTitleProps, 'className' | 'canvasTooltip'>) {
  const { t } = useTranslation();
  const inputRef = useRef<HTMLInputElement>(null);
  const settled = useRef(false);
  const latest = useRef({ title, onCommit });
  latest.current = { title, onCommit };

  const finish = (keep: boolean) => {
    if (settled.current) return;
    settled.current = true;
    const value = inputRef.current?.value.trim() ?? latest.current.title;
    if (keep && value !== latest.current.title) latest.current.onCommit(value);
    stopTitleEdit(nodeId);
  };

  useLayoutEffect(() => {
    inputRef.current?.focus({ preventScroll: true });
    inputRef.current?.select();
  }, []);

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'Enter') {
      event.preventDefault();
      finish(true);
    } else if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      finish(false);
    }
  };

  return (
    <input
      ref={inputRef}
      className="bio-title-input nodrag nopan nowheel"
      defaultValue={title}
      aria-label={t('canvas.rename.fieldLabel')}
      spellCheck={false}
      onKeyDown={onKeyDown}
      onBlur={() => finish(true)}
      onDoubleClick={event => event.stopPropagation()}
    />
  );
}

export default function InlineTitle({ nodeId, title, className, canvasTooltip = false, onCommit }: InlineTitleProps) {
  const editing = useAtomValue(useMemo(() => selectAtom(editingTitleAtom, id => id === nodeId), [nodeId]));
  if (editing) return <TitleField nodeId={nodeId} title={title} onCommit={onCommit} />;
  return (
    <span
      className={className}
      title={canvasTooltip ? undefined : title}
      data-node-title={canvasTooltip ? '' : undefined}
      onDoubleClick={event => {
        // The title's own gesture: not the node's (entering a subgraph) nor the canvas's.
        event.stopPropagation();
        startTitleEdit(nodeId);
      }}
    >
      {title}
    </span>
  );
}
