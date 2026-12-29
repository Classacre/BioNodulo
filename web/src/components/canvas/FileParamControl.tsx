// A parameter that names a file or a folder: the path field, a Browse button
// that opens the workspace picker, and a drop target for a row dragged from the
// Workspace panel: a file, or for a folder parameter a folder too. Choosing or
// dropping a path commits it at once.
import { lazy, useState, type DragEvent, type KeyboardEvent, type ReactNode, type SyntheticEvent } from 'react';
import { useTranslation } from 'react-i18next';
import type { InputSpec } from '../../types';
import { listIn } from '../../utils/paramValidation';
import { LazySurface } from '../layout/ErrorBoundary';
import { DelayedLoadingDialog } from '../ui/DelayedLoadingDialog';

// Loaded with the first Browse.
const WorkspaceFilePicker = lazy(() => import('./WorkspaceFilePicker'));

/** What a Workspace panel row carries when it is dragged (WorkspacePanel). */
export const WORKSPACE_FILE_DRAG = 'application/bionodulo-workspace-file';
/** The same for the row of a folder, which only a folder parameter takes. */
export const WORKSPACE_FOLDER_DRAG = 'application/bionodulo-workspace-folder';

/** A parameter edited as a path: a file or folder the node reads, or a text parameter the catalogue marks as one. */
export function isFileParamSpec(spec: InputSpec): boolean {
  return spec.type === 'FILE' || Boolean(spec.brings_in)
    || (spec.type === 'STRING' && (Boolean(spec.accept) || spec.directory === true));
}

/** A path as it was typed or pasted: "Copy as path" of Windows puts it in quotes, which are no part of it. */
export function typedPath(text: string): string {
  return /^\s*"([^"]+)"\s*$/.exec(text)?.[1] ?? text;
}

/** The paths typed for a parameter that takes several: one on each line, or a JSON list. Always a list, but nothing typed is no value. */
export function typedPaths(text: string): string[] | '' {
  const list = listIn(text);
  const lines = Array.isArray(list) && list.every(item => typeof item === 'string') ? list : text.split('\n');
  const paths = lines.map(line => typedPath(line).trim()).filter(Boolean);
  return paths.length ? paths : '';
}

// The picker is drawn over the page but sits inside the node in the React
// tree, where its clicks, keys and focus would reach the node (selecting it)
// and the canvas. They end here.
const stop = (event: SyntheticEvent) => event.stopPropagation();

interface FileParamControlProps {
  spec: InputSpec;
  /** The parameter's label, for the Browse button's name. */
  label: string;
  onPick: (path: string) => void;
  /** The path field. */
  children: ReactNode;
}

export default function FileParamControl({ spec, label, onPick, children }: FileParamControlProps) {
  const { t } = useTranslation();
  const [dropTarget, setDropTarget] = useState(false);
  const [picking, setPicking] = useState(false);
  const directory = spec.directory === true || spec.brings_in === 'folder';
  const carried = ({ dataTransfer }: DragEvent) => [WORKSPACE_FILE_DRAG, ...(directory ? [WORKSPACE_FOLDER_DRAG] : [])]
    .find(type => dataTransfer.types.includes(type));
  const close = () => setPicking(false);
  // A key stopped here does not reach the dialog stack either, which would
  // close the picker (or the dialog shown while it loads, or when it cannot be
  // loaded) on Escape.
  const onPickerKeyDown = (event: KeyboardEvent) => {
    event.stopPropagation();
    if (event.key === 'Escape' && !event.repeat && !event.nativeEvent.isComposing) close();
  };
  const accept = (event: DragEvent) => {
    if (!carried(event)) return;
    // Taken here, so the canvas does not also add an Input File node for it.
    event.preventDefault();
    event.stopPropagation();
    event.dataTransfer.dropEffect = 'copy';
    setDropTarget(true);
  };
  return (
    <span
      className={`bio-file-field${dropTarget ? ' is-drop-target' : ''}`}
      onDragEnter={accept}
      onDragOver={accept}
      onDragLeave={event => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setDropTarget(false);
      }}
      onDrop={event => {
        const type = carried(event);
        const path = type && event.dataTransfer.getData(type);
        setDropTarget(false);
        if (!path) return;
        event.preventDefault();
        event.stopPropagation();
        onPick(path);
      }}
    >
      {children}
      <button
        type="button"
        className="bio-file-browse nodrag nopan"
        aria-label={t('canvas.file.browseFor', { label })}
        aria-haspopup="dialog"
        onClick={() => setPicking(true)}
      >
        {t('canvas.file.browse')}
      </button>
      {picking && (
        <span hidden onClick={stop} onDoubleClick={stop} onMouseDown={stop} onPointerDown={stop}
          onKeyDown={onPickerKeyDown} onKeyUp={stop} onFocus={stop} onBlur={stop} onContextMenu={stop}>
          <LazySurface
            name={t('canvas.file.browse')}
            fallback={<DelayedLoadingDialog title={t('common.loading')} onClose={close} />}
            onClose={close}
          >
            <WorkspaceFilePicker
              directory={directory}
              onClose={close}
              onPick={path => {
                close();
                onPick(path);
              }}
            />
          </LazySurface>
        </span>
      )}
    </span>
  );
}
