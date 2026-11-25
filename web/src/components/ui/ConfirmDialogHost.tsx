import { useState, type FormEvent } from 'react';
import { useTranslation } from 'react-i18next';
import '../../i18n';
import { resolveDialog, useDialogQueue, type DialogRequest } from '../../state/dialogs';
import { Dialog } from './Dialog';
import { useFoundationStyles } from './FoundationStyles';

/**
 * Shows the alert, confirm, prompt and choice requests of state/dialogs, one
 * at a time, through the shared Dialog: each joins the dialog stack above
 * whatever opened it, traps focus, answers Escape (No, or no value) and gives
 * focus back.
 */
export function ConfirmDialogHost() {
  useFoundationStyles();
  const queue = useDialogQueue();
  const dialog = queue[0];
  if (!dialog) return null;
  // Keyed by request, so the next request in the queue starts fresh: its own
  // first focus, its own prompt value.
  return <ConfirmDialog key={dialog.id} dialog={dialog} />;
}

function ConfirmDialog({ dialog }: { dialog: DialogRequest }) {
  const { t } = useTranslation();
  const [promptValue, setPromptValue] = useState(dialog.kind === 'prompt' ? dialog.defaultValue ?? '' : '');
  const dismissValue = dialog.kind === 'prompt' || dialog.kind === 'choice' ? null : false;
  const dismiss = () => resolveDialog(dialog.id, dismissValue);
  const accept = () => resolveDialog(dialog.id, dialog.kind === 'prompt' ? promptValue : true);

  const title = dialog.title
    || (dialog.kind === 'alert' ? t('dialogs.alertTitle')
      : dialog.kind === 'prompt' ? t('dialogs.promptTitle')
        : t('dialogs.confirmTitle'));
  const confirmLabel = dialog.confirmLabel ?? (dialog.kind === 'alert' ? t('common.ok') : dialog.kind === 'prompt' ? t('common.save') : t('common.confirm'));
  const cancelLabel = dialog.cancelLabel ?? t('common.cancel');
  const primaryClass = dialog.tone === 'danger'
    ? 'bn-ui-button bn-ui-button-danger'
    : 'bn-ui-button bn-ui-button-primary';
  const messageId = `bn-dialog-message-${dialog.id}`;

  // A confirmation starts on Cancel, so the Enter or click that opened it
  // cannot also accept it; a choice on its primary button, whose answer keeps
  // the work; a prompt starts in its field; an alert on OK.
  const initialFocus = dialog.kind === 'prompt' ? '[data-dialog-input]'
    : dialog.kind === 'alert' || dialog.kind === 'choice' ? '[data-dialog-accept]' : '[data-dialog-cancel]';
  const choices = dialog.choices ?? [];
  const primaryChoice = choices.find(choice => choice.primary) ?? choices[0];

  // Enter in a prompt's field submits it; elsewhere Enter presses the focused button.
  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    accept();
  };

  return (
    <Dialog
      title={title}
      size="sm"
      className="confirm-dialog"
      describedBy={messageId}
      initialFocus={initialFocus}
      hideCloseButton
      onClose={dismiss}
      footer={dialog.kind === 'choice' ? (
        <>
          {choices.map(choice => (
            <button
              key={choice.value}
              className={choice === primaryChoice
                ? `bn-ui-button ${choice.danger ? 'bn-ui-button-danger' : 'bn-ui-button-primary'}`
                : 'bn-ui-button'}
              {...(choice === primaryChoice ? { 'data-dialog-accept': '' } : {})}
              onClick={() => resolveDialog(dialog.id, choice.value)}
              type="button"
            >
              {choice.label}
            </button>
          ))}
        </>
      ) : (
        <>
          {dialog.kind !== 'alert' ? (
            <button className="bn-ui-button" data-dialog-cancel onClick={dismiss} type="button">
              {cancelLabel}
            </button>
          ) : null}
          <button className={primaryClass} data-dialog-accept onClick={accept} type="button">
            {confirmLabel}
          </button>
        </>
      )}
    >
      <div id={messageId}>
        {dialog.message}
        {dialog.kind === 'prompt' ? (
          <form onSubmit={onSubmit}>
            <label className="confirm-dialog-field">
              {dialog.inputLabel ? <span>{dialog.inputLabel}</span> : null}
              <input
                className="confirm-dialog-input"
                data-dialog-input
                onChange={event => setPromptValue(event.target.value)}
                placeholder={dialog.placeholder}
                value={promptValue}
              />
            </label>
          </form>
        ) : null}
      </div>
    </Dialog>
  );
}

export default ConfirmDialogHost;
