import { useId, useLayoutEffect, useRef, useState, type MouseEvent, type ReactNode } from 'react';
import { useAtomValue } from 'jotai';
import { useTranslation } from 'react-i18next';
import Icon from '../ui/Icon';
import { TooltipBubble } from '../ui/Tooltip';
import { placeTooltip } from '../canvas/CanvasTooltip';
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
 * The "i" at the end of the message field: under the pointer or the keyboard's
 * focus it says where a message goes, and it leads to the part of the privacy
 * page about that. Escape takes the text away and nothing else. It is shown
 * also with tooltips turned off: this is the one notice of where data goes.
 */
function DataNoteMark({ sentence }: { sentence: string }) {
  const { t } = useTranslation();
  const descriptionId = useId();
  const linkRef = useRef<HTMLAnchorElement>(null);
  const bubbleRef = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [at, setAt] = useState<{ left: number; top: number } | null>(null);

  // Placed by its own size, inside the window: the drawer ends at the window's
  // edge, where a text centred over the "i" would be cut.
  useLayoutEffect(() => {
    if (!open) return;
    const place = () => {
      const link = linkRef.current;
      const bubble = bubbleRef.current;
      if (!link || !bubble) return;
      setAt(placeTooltip(
        link.getBoundingClientRect(),
        { width: bubble.offsetWidth, height: bubble.offsetHeight },
        { width: window.innerWidth, height: window.innerHeight },
      ));
    };
    // Before the drawer, the popped-out window or the canvas hears the key.
    const escape = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.isComposing) return;
      event.preventDefault();
      event.stopPropagation();
      setOpen(false);
    };
    place();
    window.addEventListener('resize', place);
    window.addEventListener('scroll', place, true);
    window.addEventListener('keydown', escape, true);
    return () => {
      setAt(null);
      window.removeEventListener('resize', place);
      window.removeEventListener('scroll', place, true);
      window.removeEventListener('keydown', escape, true);
    };
  }, [open]);

  const follow = (event: MouseEvent<HTMLAnchorElement>) => {
    event.preventDefault();
    openExternal(AI_PRIVACY_URL);
  };
  const show = () => setOpen(true);
  const hide = () => setOpen(false);

  return (
    <>
      <a
        ref={linkRef}
        className="ai-data-note"
        href={AI_PRIVACY_URL}
        target="_blank"
        rel="noopener noreferrer"
        aria-label={t('aiWorkflow.privacy.more')}
        aria-describedby={descriptionId}
        onClick={follow}
        onMouseEnter={show}
        onMouseLeave={hide}
        onFocus={show}
        onBlur={hide}
      >
        <Icon name="info" size={14} />
      </a>
      <span id={descriptionId} hidden>{sentence}</span>
      {open && (
        <TooltipBubble ref={bubbleRef} style={at ?? { left: 0, top: 0, visibility: 'hidden' }}>{sentence}</TooltipBubble>
      )}
    </>
  );
}

/**
 * The message field with, inside its right end, where a message to the hosted
 * model goes. It informs and asks for nothing.
 */
export function AssistantDataNote({ children }: { children: ReactNode }) {
  const { t } = useTranslation();
  const config = useAtomValue(cloudConfigAtom);
  const hostedSettings = useSettingsEditorMode();
  const ownProvider = useOwnProvider();
  const cloudEditor = hostedSettings || Boolean(config?.editorMode);
  const shown = cloudEditor || !ownProvider;
  return (
    <div className={`ai-input-box${shown ? ' has-note' : ''}`}>
      {children}
      {shown && (
        <DataNoteMark sentence={`${t(cloudEditor ? 'aiWorkflow.privacy.hosted' : 'aiWorkflow.privacy.withoutKey')} ${t('aiWorkflow.privacy.terms')}`} />
      )}
    </div>
  );
}
