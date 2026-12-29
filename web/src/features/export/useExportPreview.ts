// What the export dialog shows for one format: the content the format makes
// of the workflow, made when the format is chosen and again when an option
// it depends on changes. Only the newest generation is shown: an answer that
// arrives after the format or an option changed is dropped, and a format that
// heeds the signal it is given saves itself the work.

import { useEffect, useRef, useState } from 'react';
import i18n from '../../i18n';
import { logError } from '../../state/logging';
import type { Workflow } from '../../types';
import {
  exportErrorMessage, isRefusedConversion, type ExportContent, type ExportContext, type ExportOptions, type ExportSpec,
} from './exportSpecs';
import '../../i18n/locales/en-surfaces/exportModal';

export interface ExportPreview {
  /** What Download would save; null while there is none for this format and these options. */
  content: ExportContent | null;
  /** A generation is under way; what `content` shows may be about to change. */
  generating: boolean;
  error: string | null;
}

export function useExportPreview(spec: ExportSpec, workflow: Workflow, options: ExportOptions, context: ExportContext = {}): ExportPreview {
  const [preview, setPreview] = useState<ExportPreview & { format: string }>({
    format: spec.id, content: null, generating: true, error: null,
  });
  const optionsRef = useRef(options);
  optionsRef.current = options;
  // The catalogue can arrive while the dialog is open. Only a format that uses
  // it is made again: another one may be a conversion by the server.
  const catalogue = spec.usesCatalogue ? context.objectInfo : undefined;
  const contextRef = useRef(context);
  contextRef.current = context;
  const optionsKey = spec.dependsOn.map(key => String(options[key])).join('\u0000');

  useEffect(() => {
    const wanted = new AbortController();
    // The same format keeps showing its last content while it is made again
    // (an image while its resolution is dragged); another format starts empty.
    setPreview(previous => ({
      format: spec.id,
      content: previous.format === spec.id ? previous.content : null,
      generating: true,
      error: null,
    }));
    spec.generate(workflow, optionsRef.current, { ...contextRef.current, signal: wanted.signal }).then(content => {
      if (wanted.signal.aborted) return;
      setPreview({ format: spec.id, content, generating: false, error: null });
    }, (error: unknown) => {
      if (wanted.signal.aborted) return;
      // A refusal is shown in the dialog with its reason; only a fault is logged.
      if (!isRefusedConversion(error)) logError('exportModal.generate', error);
      setPreview({
        format: spec.id,
        content: null,
        generating: false,
        error: spec.id === 'image' ? i18n.t('exportModal.thumbnailRenderFailed') : exportErrorMessage(error),
      });
    });
    return () => wanted.abort();
  }, [spec, workflow, optionsKey, catalogue]);

  // A render that has not caught up with a change of format shows nothing of the previous one.
  if (preview.format !== spec.id) return { content: null, generating: true, error: null };
  return { content: preview.content, generating: preview.generating, error: preview.error };
}
