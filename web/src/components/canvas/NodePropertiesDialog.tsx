// Node info + edit-properties modal, opened from the node context menu. Shows the
// node's metadata (type / category / description / ports) and lets you rename it
// and edit its parameter values, with the same parameter controls as the node.
// A field applies its edit when it is left; Escape in a field with an edit
// reverts that field, and closing the dialog applies the field still focused.
import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Dialog } from '../ui/Dialog';
import type { WorkflowNode, ObjectInfo } from '../../types';
import { isGeneratedRegistryNodeId } from '../../utils/registryNodes';
import { getVisibleInputSpecs } from '../../utils/nodeInputVisibility';
import { resolveNodeOutputs } from '../../utils/nodeOutputs';
import { isInteractiveWidgetSpec, isInlineFileValueSpec } from '../../utils/nodeLayout';
import ParamControl from './ParamControl';

interface NodePropertiesDialogProps {
  node: WorkflowNode;
  objectInfo: ObjectInfo;
  onRename: (id: string, title: string) => void;
  onParamChange: (id: string, key: string, value: unknown) => void;
  onClose: () => void;
}

export default function NodePropertiesDialog({ node, objectInfo, onRename, onParamChange, onClose }: NodePropertiesDialogProps) {
  const { t } = useTranslation();
  const meta = node.type ? (objectInfo[node.type] || node.node_info || null) : (node.node_info || null);
  const shownTitle = node.ui?.title || meta?.display_name || node.type || '';
  const [title, setTitle] = useState(shownTitle);
  // Only a changed name is written: leaving the field as it was adds no step to the history.
  const titleEdited = useRef(false);
  const bodyRef = useRef<HTMLDivElement>(null);
  const visible = getVisibleInputSpecs(meta, node.params || {});
  const editable = [...Object.entries(visible.required), ...Object.entries(visible.optional)]
    .filter(([key, spec]) => isInteractiveWidgetSpec(spec) || isInlineFileValueSpec(meta, key, spec));
  const outputs = resolveNodeOutputs(meta, node.params || {});
  const ports = [...Object.entries(visible.required), ...Object.entries(visible.optional)]
    .filter(([key, spec]) => !editable.some(([editableKey]) => editableKey === key)
      || isInlineFileValueSpec(meta, key, spec))
    .map(([key]) => key);

  // Done, ×, the backdrop and an Escape with nothing to revert all close here.
  // The focused field is blurred first, which applies its edit while it is
  // still mounted: a field removed with the dialog never gets its blur. A
  // field holding JSON that does not parse keeps the dialog open instead of
  // losing what was typed.
  const close = () => {
    const body = bodyRef.current;
    const focused = document.activeElement;
    if (body && focused instanceof HTMLElement && body.contains(focused)) focused.blur();
    const invalid = body
      ? Array.from(body.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>('input, textarea'))
        .find(field => field.validity.customError)
      : undefined;
    if (invalid) {
      invalid.focus();
      invalid.reportValidity();
      return;
    }
    onClose();
  };

  return (
    <Dialog
      title={t('canvas.props.title')}
      width={480}
      className="bio-props-dialog"
      onClose={close}
      footer={<button type="button" className="bn-ui-button" onClick={close}>{t('common.done')}</button>}
    >
      <div className="bio-props-body" ref={bodyRef}>
        <label className="bio-props-field">
          <span>{t('canvas.props.name')}</span>
          <input
            type="text"
            value={title}
            onChange={e => { setTitle(e.target.value); titleEdited.current = true; }}
            onBlur={() => {
              if (titleEdited.current && title !== shownTitle) onRename(node.id, title);
              titleEdited.current = false;
            }}
            onKeyDown={e => {
              if (e.key !== 'Escape' || !titleEdited.current || title === shownTitle) return;
              // Claimed, so the dialog's Escape leaves it open (see state/dialogStack).
              e.preventDefault();
              titleEdited.current = false;
              setTitle(shownTitle);
            }}
          />
        </label>
        <div className="bio-props-meta">
          <div><b>{t('canvas.props.type')}:</b> {node.type}</div>
          {meta?.category && <div><b>{t('canvas.props.category')}:</b> {meta.category}</div>}
          {meta?.description && <p className="bio-props-desc">{meta.description}</p>}
          {(isGeneratedRegistryNodeId(node.type) || meta?.registry_origin?.execution_status === 'definition_only') && <p className="bio-props-desc" role="status">{t('registry.definitionOnly')}{meta?.registry_origin?.blockers?.length ? `: ${meta.registry_origin.blockers.join('; ')}` : ''}</p>}
        </div>

        {editable.length > 0 && (
          <section className="bio-props-section">
            <h4>{t('canvas.props.parameters')}</h4>
            {editable.map(([key, spec]) => (
              <ParamControl key={key} variant="dialog" pKey={key} spec={spec} value={node.params?.[key]}
                optional={Object.prototype.hasOwnProperty.call(visible.optional, key)} onCommit={v => onParamChange(node.id, key, v)} />
            ))}
          </section>
        )}

        {(ports.length > 0 || outputs.length > 0) && (
          <section className="bio-props-section bio-props-ports">
            {ports.length > 0 && <div><b>{t('canvas.props.inputs')}:</b> {ports.join(', ')}</div>}
            {outputs.length > 0 && <div><b>{t('canvas.props.outputs')}:</b> {outputs.map(o => o.name).join(', ')}</div>}
          </section>
        )}

        {/* Provenance. The canvas rewrite replaced NodeInfoPanel with this
            dialog but did not carry its citation block across, so DOIs and
            citation text stopped appearing anywhere in the UI while the
            backend kept serving them for all 947 nodes. For a scientific
            tool this is how users credit the software their results depend
            on, so it is not decoration. */}
        {(meta?.version || meta?.citation_dois?.length || meta?.citation_text
          || meta?.citation_urls?.length || meta?.documentation_url) && (
          <section className="bio-props-section bio-props-provenance">
            <h4>{t('nodeDetails.metadata')}</h4>
            {meta?.version && (
              <div><b>{t('nodeDetails.version')}:</b> {meta.version}</div>
            )}
            {meta?.citation_dois && meta.citation_dois.length > 0 && (
              <div><b>{t('nodeDetails.doi')}</b> {meta.citation_dois.join(', ')}</div>
            )}
            {meta?.citation_text && (
              <div><b>{t('nodeDetails.citation')}:</b> {meta.citation_text}</div>
            )}
            {meta?.citation_urls && meta.citation_urls.length > 0 && (
              <div className="bio-props-links">
                {meta.citation_urls.map(url => (
                  <a key={url} href={url} target="_blank" rel="noopener noreferrer">{url}</a>
                ))}
              </div>
            )}
            {meta?.documentation_url && (
              <div className="bio-props-links">
                <a href={meta.documentation_url} target="_blank" rel="noopener noreferrer">
                  {t('nodeDetails.openDocumentationLink')}
                </a>
              </div>
            )}
          </section>
        )}
      </div>
    </Dialog>
  );
}
