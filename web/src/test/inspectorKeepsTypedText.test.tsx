// A run start opens the Runs panel when the person asked for that. It does not
// take the right side from the Inspector while a field there has the focus:
// the field would go, and what was typed in it with it. The real Inspector
// fields, the real opener, and a right dock that shows what rightDockAtom says,
// as the editor shell does.
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { getDefaultStore, useAtomValue } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setLanguage } from '../i18n';
import InspectorParams, { type ParamLink } from '../features/inspector/InspectorParams';
import { inspectorSectionsAtom } from '../features/inspector/inspectorState';
import { rightDockAtom } from '../features/layout/dockLayout';
import { closeRightDock, openRightDock } from '../features/layout/layoutActions';
import { revealRunsOnStart } from '../features/runs/runProgress';
import { setSetting } from '../settings/store';
import type { NodeMetadata } from '../types';

const store = getDefaultStore();
const tool: NodeMetadata = {
  id: 'tool', display_name: 'Trim reads', category: 'trimming',
  input_types: { required: { adapter: { type: 'STRING', default: 'AGATC', description: 'Adapter' } }, optional: {} },
} as NodeMetadata;
const NO_LINKS: ReadonlyMap<string, ParamLink> = new Map();

function Shell({ onParam }: { onParam: (...args: unknown[]) => void }) {
  const dock = useAtomValue(rightDockAtom);
  return (
    <>
      <button type="button">Run</button>
      {dock && (
        <div className="right-dock" data-dock={dock}>
          {dock === 'inspector' && (
            <InspectorParams meta={tool} params={{}} links={NO_LINKS} kept={[]} onParam={onParam as never} onShowOnNode={() => {}} />
          )}
          {dock === 'runs' && <div>Runs panel</div>}
        </div>
      )}
    </>
  );
}

const adapterField = () => document.querySelector<HTMLInputElement>('[data-param="adapter"] input, [data-param="adapter"] textarea')!;

beforeEach(async () => {
  await setLanguage('en');
  store.set(inspectorSectionsAtom, { required: true, optional: true, advanced: false });
  setSetting('bionodulo.runs.openOnRun', true);
});
afterEach(() => {
  cleanup();
  act(() => { closeRightDock('runs'); closeRightDock('inspector'); });
  setSetting('bionodulo.runs.openOnRun', false);
});

describe('a run start and the Inspector', () => {
  it('leaves the Inspector open while a field in it is being typed in, and the field commits on leaving it', () => {
    act(() => openRightDock('inspector'));
    const onParam = vi.fn();
    render(<Shell onParam={onParam} />);
    const field = adapterField();
    field.focus();
    fireEvent.change(field, { target: { value: 'TYPED-NOT-COMMITTED' } });

    act(() => revealRunsOnStart());
    expect(store.get(rightDockAtom)).toBe('inspector');
    expect(screen.queryByText('Runs panel')).toBeNull();
    expect(adapterField()).toHaveValue('TYPED-NOT-COMMITTED');
    fireEvent.blur(adapterField());
    expect(onParam).toHaveBeenCalledTimes(1);
    expect(onParam.mock.calls[0]).toContain('TYPED-NOT-COMMITTED');
  });

  it('opens Runs when the focus is elsewhere, as after a press of Run', () => {
    act(() => openRightDock('inspector'));
    render(<Shell onParam={vi.fn()} />);
    screen.getByRole('button', { name: 'Run' }).focus();
    act(() => revealRunsOnStart());
    expect(store.get(rightDockAtom)).toBe('runs');
    expect(screen.getByText('Runs panel')).toBeInTheDocument();
  });

  it('opens Runs over an Inspector that has no field in use', () => {
    act(() => openRightDock('inspector'));
    render(<Shell onParam={vi.fn()} />);
    act(() => revealRunsOnStart());
    expect(store.get(rightDockAtom)).toBe('runs');
  });
});
