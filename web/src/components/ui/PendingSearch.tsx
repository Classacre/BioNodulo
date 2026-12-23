import { useEffect, useState, type RefObject } from 'react';
import { LOADING_DIALOG_DELAY_MS } from './DelayedLoadingDialog';
import Icon from './Icon';
import { Spinner } from './Spinner';

/** What the person did in a search before its part was there; the search starts from it. */
export interface TypedAhead {
  text: string;
  /** Enter was pressed on `text`: it acts once the results are there. */
  enter: boolean;
  /** Arrow presses since the text last changed, down minus up: the search moves its highlight by them, then acts on Enter. */
  moves: number;
  /** The waiting search was drawn, so the search that takes its place does not animate in. */
  drawn: boolean;
}
export const nothingTyped = (): TypedAhead => ({ text: '', enter: false, moves: 0, drawn: false });

/** False for the first moments, in which nothing is drawn (DelayedLoadingDialog.tsx). */
export function usePendingShown(typed: TypedAhead): boolean {
  const [shown, setShown] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => { typed.drawn = true; setShown(true); }, LOADING_DIALOG_DELAY_MS);
    return () => clearTimeout(timer);
  }, [typed]);
  return shown;
}

/** The search box of a search whose part is on its way: a real field, so every keyboard and input method works in it. */
export function PendingSearch({ inputRef, typed, label, placeholder, className, inputClass, iconSize, onComposing }: {
  /** Whoever draws the box puts the focus in it: a dialog first notes where the focus was. */
  inputRef: RefObject<HTMLInputElement | null>;
  typed: TypedAhead; label: string; placeholder: string; className: string; inputClass: string; iconSize: number;
  /** While an input method composes, the search must not take the field's place. */
  onComposing: (composing: boolean) => void;
}) {
  return (
    <div
      className={className} aria-busy="true"
      // A press beside the text keeps the caret where it is.
      onMouseDown={event => { if (event.target !== inputRef.current) event.preventDefault(); }}
    >
      <Icon name="search" size={iconSize} />
      <input
        ref={inputRef} className={inputClass} aria-label={label} placeholder={placeholder}
        defaultValue="" autoComplete="off" spellCheck={false}
        onCompositionStart={() => onComposing(true)}
        // Read here too: some browsers send the last change after this, when the field is gone.
        onCompositionEnd={event => { typed.text = event.currentTarget.value; onComposing(false); }}
        onChange={event => { typed.text = event.target.value; typed.enter = false; typed.moves = 0; }}
        onKeyDown={event => {
          if (event.nativeEvent.isComposing) return;
          const arrow = event.key === 'ArrowDown' || event.key === 'ArrowUp';
          if (arrow || event.key === 'Enter') event.preventDefault();
          if (arrow) {
            typed.enter = false;
            typed.moves += event.key === 'ArrowDown' ? 1 : -1;
          }
          else if (event.key === 'Enter') typed.enter = typed.text.trim() !== '';
        }}
      />
      <Spinner size="sm" />
    </div>
  );
}
