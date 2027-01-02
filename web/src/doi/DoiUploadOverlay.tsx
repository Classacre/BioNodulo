// Drag-and-drop overlay shown when a DOI's full text is closed-access: the
// visitor drops the paper's PDF and the analysis continues with it.
import { useCallback, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { DoiUploadRequest } from '../doi/doiFlow';

export function DoiUploadOverlay({
  request,
}: {
  request: DoiUploadRequest;
}) {
  const { t } = useTranslation();
  const [dragOver, setDragOver] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  const handleFiles = useCallback(
    (files: FileList | null) => {
      const file = files?.[0];
      if (!file) return;
      request.onFile(file);
    },
    [request],
  );

  return (
    <div
      style={{
        position: 'fixed',
        inset: 0,
        zIndex: 40,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        background: 'rgba(0, 0, 0, 0.45)',
      }}
      onDragOver={(e) => {
        e.preventDefault();
        setDragOver(true);
      }}
      onDragLeave={() => setDragOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDragOver(false);
        handleFiles(e.dataTransfer.files);
      }}
    >
      <div
        style={{
          maxWidth: 480,
          margin: 16,
          padding: 28,
          borderRadius: 12,
          background: 'var(--surface)',
          color: 'var(--text)',
          boxShadow: '0 20px 60px rgba(0,0,0,0.35)',
          textAlign: 'center',
        }}
      >
        <h2 style={{ margin: '0 0 8px', fontSize: 20, fontWeight: 700 }}>
          {t('doiFlow.uploadTitle')}
        </h2>
        <p style={{ margin: '0 0 4px', fontSize: 14, color: 'var(--muted, #64748b)' }}>
          {request.paperTitle}
        </p>
        <p style={{ margin: '0 0 20px', fontSize: 14, color: 'var(--muted, #64748b)' }}>
          {t('doiFlow.uploadBody')}
        </p>
        <button
          type="button"
          onClick={() => inputRef.current?.click()}
          style={{
            display: 'block',
            width: '100%',
            padding: '28px 16px',
            borderRadius: 10,
            border: `2px dashed ${dragOver ? 'var(--accent)' : 'var(--border)'}`,
            background: dragOver ? 'var(--accent-soft)' : 'transparent',
            color: 'var(--text)',
            fontSize: 14,
            cursor: 'pointer',
          }}
        >
          {t('doiFlow.uploadDropzone')}
        </button>
        {request.cost && (
          <p style={{ margin: '12px 0 0', fontSize: 14, color: 'var(--text)' }}>
            {request.cost}
          </p>
        )}
        {request.refusal && (
          <p role="alert" style={{ margin: '12px 0 0', fontSize: 14, color: 'var(--danger)' }}>
            {request.refusal}
          </p>
        )}
        <input
          ref={inputRef}
          type="file"
          accept="application/pdf,.pdf"
          style={{ display: 'none' }}
          onChange={(e) => handleFiles(e.target.files)}
        />
        <button
          type="button"
          onClick={request.onCancel}
          style={{
            marginTop: 14,
            background: 'none',
            border: 'none',
            color: 'var(--muted, #64748b)',
            fontSize: 13,
            cursor: 'pointer',
            textDecoration: 'underline',
          }}
        >
          {t('doiFlow.uploadCancel')}
        </button>
      </div>
    </div>
  );
}
