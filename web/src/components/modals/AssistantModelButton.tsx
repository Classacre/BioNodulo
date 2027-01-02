import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { AssistantModel } from '@bionodulo/contract';
import Icon from '../ui/Icon';
import { Menu, type MenuItem } from '../ui/Menu';
import { setSetting } from '../../settings/store';
import '../../i18n/locales/en-surfaces/aiWorkflow';
import '../../styles/ux/assistant-models.css';

/**
 * The model that answers the next message, and the menu to choose another by
 * its maker and what an answer costs. For a team with private AI; the website
 * lists the models, the first one as the one it would take itself.
 */
export function AssistantModelButton({ models, model }: { models: readonly AssistantModel[]; model: AssistantModel }) {
  const { t } = useTranslation();
  const buttonRef = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);

  const choose = (id: string) => {
    setSetting('bionodulo.ai.assistantModel', id);
    buttonRef.current?.focus({ preventScroll: true });
    setOpen(false);
  };

  const items: MenuItem[] = [
    ...models.map((offered): MenuItem => ({
      key: offered.id,
      kind: 'custom',
      render: () => (
        <button
          type="button"
          className="bio-context-item"
          role="menuitemradio"
          aria-checked={offered.id === model.id}
          // The menu starts at the chosen model. Its arrow keys move the focus without scrolling, and the list may be longer than the menu.
          autoFocus={offered.id === model.id}
          onFocus={event => event.currentTarget.scrollIntoView({ block: 'nearest' })}
          onClick={() => choose(offered.id)}
        >
          <span className="bio-context-item-icon" aria-hidden>
            <span className="bio-context-item-mark" data-kind="radio" data-checked={offered.id === model.id} />
          </span>
          <span className="ai-model-option">
            <span>{offered.name}</span>{' '}
            {!offered.name.toLowerCase().includes(offered.maker.toLowerCase()) && <><span className="ai-model-maker">{offered.maker}</span>{' '}</>}
            <span className="ai-model-cost">{t('aiWorkflow.models.cost', { count: offered.creditsPerAnswer })}</span>
          </span>
        </button>
      ),
    })),
    { key: 'note', kind: 'custom', render: () => <div className="ai-model-note">{t('aiWorkflow.models.note')}</div> },
  ];

  return (
    <>
      <button
        ref={buttonRef}
        type="button"
        className="btn btn-ghost ai-model-button"
        title={t('aiWorkflow.models.choose')}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        <span>{model.name}</span>
        <Icon name="chevronDown" size={12} />
      </button>
      {open && (
        <Menu
          items={items}
          anchorRef={buttonRef}
          initialFocus="none"
          label={t('aiWorkflow.models.choose')}
          className="ai-model-menu"
          onClose={() => setOpen(false)}
        />
      )}
    </>
  );
}
