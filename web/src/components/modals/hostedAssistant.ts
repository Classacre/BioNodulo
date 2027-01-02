// Who answers the next message: a provider of the person's own, private AI of
// their team, or free services. The assistant's window says it, and sends the
// chosen model, from this one place.

import { useAtomValue } from 'jotai';
import type { AssistantModel, AssistantService } from '@bionodulo/contract';
import { useSetting, useSettingsAsBackend, useSettingsEditorMode } from '../../settings/store';
import { cloudAccountAtom, cloudConfigAtom } from '../../state/appAtoms';

interface HostedAssistant {
  /** The cloud editor, where no provider of one's own can be set. */
  cloudEditor: boolean;
  /** False when the message is sure to go to a provider the person chose: a key or an address of their own, or their LiteLLM proxy. */
  mayAnswer: boolean;
  /** What the website last said of this team's assistant; undefined while it said nothing. Each answer is a new object. */
  offered: AssistantService | null | undefined;
  /** Private AI, when the website says that it answers this team and the hosted assistant is sure to be asked; else null. */
  service: AssistantService | null;
  /** The private models to choose from: also while the page cannot tell which provider is asked, because one of the person's own is not told of them. */
  models: readonly AssistantModel[];
  /** The one to ask for: the remembered one while the website lists it, else its first one. */
  model: AssistantModel | null;
  /** The team the person works in, where this page knows it. */
  teamId: string | null;
}

/** Follows the rule of `_llm_runtime_settings` in bionodulo/api/ai_routes.py. */
export function useHostedAssistant(): HostedAssistant {
  const config = useAtomValue(cloudConfigAtom);
  const offered = useAtomValue(cloudAccountAtom)?.assistant;
  const hostedSettings = useSettingsEditorMode();
  // False also while the page cannot tell what the backend's settings are.
  const known = useSettingsAsBackend();
  const [provider] = useSetting('bionodulo.llm.provider');
  const [key] = useSetting('bionodulo.llm.apiKey');
  const [address] = useSetting('bionodulo.llm.baseUrl');
  const [remembered] = useSetting('bionodulo.ai.assistantModel');

  const cloudEditor = hostedSettings || Boolean(config?.editorMode);
  const ownProvider = known && (key !== '' || address.trim() !== '' || provider === 'litellm');
  const mayAnswer = cloudEditor || !ownProvider;
  const models = offered?.private && mayAnswer ? offered.models : [];
  return {
    cloudEditor,
    mayAnswer,
    offered,
    service: offered?.private && (cloudEditor || (known && mayAnswer)) ? offered : null,
    models,
    model: models.find(({ id }) => id === remembered) ?? models[0] ?? null,
    teamId: config?.team?.id ?? null,
  };
}
