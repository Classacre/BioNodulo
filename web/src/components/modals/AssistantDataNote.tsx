import type { MouseEvent } from 'react';
import { useAtomValue } from 'jotai';
import { useTranslation } from 'react-i18next';
import Icon from '../ui/Icon';
import { cloudConfigAtom } from '../../state/appAtoms';
import { useSetting, useSettingsAsBackend, useSettingsEditorMode } from '../../settings/store';
import { AI_PRIVACY_URL, openExternal } from '../../utils/links';
import '../../i18n/locales/en-surfaces/aiWorkflow';

/**
 * Whether the next message is sure to go to a provider the person chose: a
 * key or an address of their own, or their LiteLLM proxy. This is the rule of
 * `_llm_runtime_settings` in bionodulo/api/ai_routes.py. False also while the
 * page cannot tell.
 */
function useOwnProvider(): boolean {
  const known = useSettingsAsBackend();
  const [provider] = useSetting('bionodulo.llm.provider');
  const [key] = useSetting('bionodulo.llm.apiKey');
  const [address] = useSetting('bionodulo.llm.baseUrl');
  return known && (key !== '' || address.trim() !== '' || provider === 'litellm');
}

/**
 * Says where a message to the hosted model goes, beside the field it is typed
 * in. It informs and asks for nothing.
 */
export function AssistantDataNote() {
  const { t } = useTranslation();
  const config = useAtomValue(cloudConfigAtom);
  const hostedSettings = useSettingsEditorMode();
  const ownProvider = useOwnProvider();
  const cloudEditor = hostedSettings || Boolean(config?.editorMode);
  if (!cloudEditor && ownProvider) return null;
  const open = (event: MouseEvent<HTMLAnchorElement>) => {
    event.preventDefault();
    openExternal(AI_PRIVACY_URL);
  };
  return (
    <p className="ai-step-propose-elsewhere workspace-cloud-hint">
      <Icon name="info" size={12} />
      <span>
        {t(cloudEditor ? 'aiWorkflow.privacy.hosted' : 'aiWorkflow.privacy.withoutKey')} {t('aiWorkflow.privacy.terms')}{' '}
        <a href={AI_PRIVACY_URL} target="_blank" rel="noopener noreferrer" onClick={open} style={{ color: 'var(--text-link)', textDecoration: 'underline' }}>{t('aiWorkflow.privacy.more')}</a>
      </span>
    </p>
  );
}
