import { useId, useLayoutEffect, useRef, useState, type MouseEvent, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import Icon from '../ui/Icon';
import { TooltipBubble } from '../ui/Tooltip';
import { placeTooltip } from '../canvas/CanvasTooltip';
import { AI_PRIVACY_URL, openExternal } from '../../utils/links';
import { useHostedAssistant } from './hostedAssistant';
import '../../i18n/locales/en-surfaces/aiWorkflow';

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
  const { cloudEditor, mayAnswer, service } = useHostedAssistant();
  const sentence = `${service
    ? `${t('aiWorkflow.privacy.private')} ${t('aiWorkflow.privacy.privateTerms')}`
    : `${t(cloudEditor ? 'aiWorkflow.privacy.hosted' : 'aiWorkflow.privacy.withoutKey')} ${t('aiWorkflow.privacy.terms')}`
  } ${t('aiWorkflow.privacy.literature')}`;
  return (
    <div className={`ai-input-box${mayAnswer ? ' has-note' : ''}`}>
      {children}
      {mayAnswer && <DataNoteMark sentence={sentence} />}
    </div>
  );
}
