import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { listPaletteProviders } from '../../commands/paletteProviders';
import { useNodeSearches } from '../../features/nodeSearch/searchesOnFirstUse';
import { closeCommandPalette, useCommandPaletteOpen, useCommandPaletteScope } from '../../state/commandPalette';
import { Dialog } from './Dialog';
import { nothingTyped, PendingSearch, usePendingShown, type TypedAhead } from './PendingSearch';

function PendingPalette({ typed, scope, onComposing }: { typed: TypedAhead; scope: string | null; onComposing: (on: boolean) => void }) {
  const { t } = useTranslation();
  const shown = usePendingShown(typed);
  const inputRef = useRef<HTMLInputElement>(null);
  const placeholderKey = listPaletteProviders().find(provider => provider.id === scope)?.placeholderKey;
  return (
    <Dialog
      title={t('commandPalette.title')} placement="top" hideTitle initialFocus={inputRef} onClose={closeCommandPalette}
      className={shown ? 'bn-ui-command' : 'bn-ui-command is-pending'}
    >
      <PendingSearch
        inputRef={inputRef} typed={typed} label={t('commandPalette.searchLabel')} placeholder={t(placeholderKey ?? 'commandPalette.placeholder')}
        className="bn-ui-command-input-wrap" inputClass="bn-ui-command-input" iconSize={16} onComposing={onComposing}
      />
    </Dialog>
  );
}

function OpenPalette({ scope }: { scope: string | null }) {
  const searches = useNodeSearches(closeCommandPalette);
  const [typed] = useState(nothingTyped);
  const [composing, setComposing] = useState(false);
  return searches && !composing
    ? <searches.CommandPaletteBody typed={typed} />
    : <PendingPalette typed={typed} scope={scope} onComposing={setComposing} />;
}

/**
 * The command palette. Nothing is computed while it is closed: the body, with
 * its subscriptions and its command list, exists only while the palette is open.
 */
export function CommandPaletteHost() {
  const open = useCommandPaletteOpen();
  const scope = useCommandPaletteScope();
  if (!open || typeof document === 'undefined') return null;
  // A palette opened for another provider starts afresh, with an empty query.
  return <OpenPalette key={scope ?? ''} scope={scope} />;
}
