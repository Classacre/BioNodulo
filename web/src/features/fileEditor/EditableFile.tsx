// A file in the viewer, and the way from there into the editor and back. The
// editor loads with the first Edit.
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import Icon from '../../components/ui/Icon';
import { alertDialog } from '../../state/dialogs';
import { logError } from '../../state/logging';
import FileViewer, { type FileViewerProps } from '../fileViewer/FileViewer';
import { isEditable } from './editable';
import type { OpenText } from './encoding';
import type { FileTarget } from './targets';
import type { Leave } from './useLeave';
import '../../i18n/locales/en-surfaces/fileEditor';

type Editor = typeof import('./FileEditor');

export interface EditableFileProps extends Omit<FileViewerProps, 'children'> {
  /** The whole file; left out when it is too large to be edited. */
  bytes?: Uint8Array<ArrayBuffer>;
  /** Null where nothing may be written. */
  target: FileTarget | null;
  leave: Leave;
  /** The file was saved, or read again, and holds this now. */
  onSaved: (bytes: Uint8Array<ArrayBuffer>) => void;
  onEditing?: (editing: boolean) => void;
}

export default function EditableFile({ name, text, cut, bytes, target, leave, onSaved, onEditing }: EditableFileProps) {
  const { t } = useTranslation();
  const [editing, setEditing] = useState<{ Editor: Editor['default']; opened: OpenText; bytes: Uint8Array<ArrayBuffer> } | null>(null);
  const [copiedTo, setCopiedTo] = useState('');
  const alive = useRef(false);
  // Before the first press can come.
  useLayoutEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  useEffect(() => { onEditing?.(editing !== null); }, [editing, onEditing]);

  if (!target || !isEditable(name)) return <FileViewer name={name} text={text} cut={cut} />;

  const start = async (file: Uint8Array<ArrayBuffer>) => {
    try {
      const { default: Editor, openText } = await import('./FileEditor');
      if (!alive.current) return;
      const opened = openText(file);
      if (!opened) { await alertDialog(t('fileEditor.notKept')); return; }
      setCopiedTo('');
      setEditing({ Editor, opened, bytes: file });
    } catch (error) {
      logError('fileEditor.load', error);
      await alertDialog(t('fileEditor.notLoaded'));
    }
  };

  if (editing) {
    return (
      <editing.Editor
        name={name} opened={editing.opened} bytes={editing.bytes} target={target} leave={leave} onSaved={onSaved}
        onClose={copy => { setEditing(null); if (copy) setCopiedTo(copy); }}
      />
    );
  }
  return (
    <>
      {copiedTo && (
        <p className="file-editor-copied" role="status">{t(target.copyOnly === 'cloud' ? 'fileEditor.copiedToCloud' : 'fileEditor.copiedTo', { place: copiedTo })}</p>
      )}
      <FileViewer name={name} text={text} cut={cut}>
        <button type="button" className="btn btn-sm" disabled={!bytes} title={bytes ? undefined : t('fileEditor.tooLarge')} onClick={() => { void start(bytes!); }}>
          <Icon name="edit" size={12} /> {t('fileEditor.edit')}
        </button>
      </FileViewer>
    </>
  );
}
