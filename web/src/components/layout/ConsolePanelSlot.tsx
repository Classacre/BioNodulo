import { useLayoutEffect, useRef, type ReactNode } from 'react';
import { useAtomValue } from 'jotai';
import { consoleElementAtom } from '../../state/layoutAtoms';

/** Suspend presentation without losing a panel's unsent work or open intent. */
export default function ConsolePanelSlot({ suspended, children }: { suspended: boolean; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  // The console that takes over usually mounts in the same commit, after this
  // slot has stepped aside: focus taken from the slot waits for it.
  const consoleElement = useAtomValue(consoleElementAtom);
  const handOff = useRef(false);
  useLayoutEffect(() => {
    const focused = document.activeElement;
    if (suspended && focused instanceof HTMLElement && ref.current?.contains(focused)) {
      focused.blur();
      handOff.current = true;
    }
    if (!suspended) handOff.current = false;
    if (handOff.current && consoleElement) {
      handOff.current = false;
      consoleElement.focus();
    }
  }, [consoleElement, suspended]);
  return <div ref={ref} className={`console-panel-slot${suspended ? ' is-suspended' : ''}`}
    data-console-panel inert={suspended} aria-hidden={suspended || undefined}>{children}</div>;
}
