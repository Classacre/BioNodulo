import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { ReactFlowProvider } from '@xyflow/react';
import { getDefaultStore } from 'jotai';
import { afterEach, describe, expect, it, vi } from 'vitest';
import rawMetadata from '../../../bionodulo/nodes/node_metadata.json';
import NodeWidgets from '../components/canvas/NodeWidgets';
import { canvasLowDetailAtom } from '../components/canvas/ZoomLod';
import { normalizeObjectInfo } from '../hooks/data/useObjectInfo';
import NodePropertiesDialog from '../components/canvas/NodePropertiesDialog';
import { BioNodeActionsContext, type BioNodeActions } from '../components/canvas/bioNodeActions';
import type { NodeMetadata } from '../types';
import { defaultsFor } from '../utils';
import { partitionParams, type ParamsExpanded } from '../utils/paramVisibility';

// The key, and the count of a counted string after it.
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string, options?: { count?: number }) => (options?.count === undefined ? key : `${key}:${options.count}`) }),
}));
afterEach(() => {
  cleanup();
  getDefaultStore().set(canvasLowDetailAtom, false);
});

const meta: NodeMetadata = {
  id: 'generated', display_name: 'Generated tool', category: 'Generated',
  input_types: { optional: {
    count: { type: 'INT' }, choice: { type: 'STRING', options: ['alpha', 'beta'] },
    record: { type: 'JSON' }, enabled: { type: 'BOOLEAN' }, pinned: { type: 'INT', default: 0 }, text: { type: 'STRING' },
    nullable_flag: { type: 'BOOLEAN', default: null },
  } },
};

describe('generated option defaults', () => {
  it('only initializes optional values explicitly declared by the tool', () => {
    expect(defaultsFor(meta)).toEqual({ pinned: 0, nullable_flag: null });
  });

  for (const surface of ['canvas', 'properties']) {
    it(`preserves unset, explicit zero, false and structured values in ${surface}`, () => {
      const changed = vi.fn();
      if (surface === 'canvas') {
        const actions = { setParam: changed } as unknown as BioNodeActions;
        render(<ReactFlowProvider><BioNodeActionsContext.Provider value={actions}>
          <NodeWidgets nodeId="n" meta={meta} params={defaultsFor(meta)} linked={[]}
            layers={partitionParams(meta, defaultsFor(meta), [], 'all')} expanded={undefined} />
        </BioNodeActionsContext.Provider></ReactFlowProvider>);
      } else {
        render(<NodePropertiesDialog node={{ id: 'n', type: 'generated', params: defaultsFor(meta) }}
          objectInfo={{ generated: meta }} onRename={vi.fn()} onClose={vi.fn()} onParamChange={changed} />);
      }
      const latest = () => changed.mock.calls[changed.mock.calls.length - 1]?.slice(0, 3);
      const count = screen.getByLabelText('Count');
      expect(count).toHaveValue('');
      fireEvent.blur(count);
      expect(changed).not.toHaveBeenCalled();
      fireEvent.change(count, { target: { value: '0' } });
      fireEvent.blur(count);
      expect(latest()).toEqual(['n', 'count', 0]);
      fireEvent.change(count, { target: { value: '' } });
      fireEvent.blur(count);
      expect(latest()).toEqual(['n', 'count', undefined]);
      expect(screen.getByLabelText('Choice')).toHaveValue('');
      expect(screen.getByLabelText('Nullable flag')).toHaveValue('');
      fireEvent.change(screen.getByLabelText('Enabled'), { target: { value: 'false' } });
      expect(latest()).toEqual(['n', 'enabled', false]);
      const record = screen.getByLabelText('Record');
      fireEvent.change(record, { target: { value: '{"forward":true}' } });
      fireEvent.blur(record);
      expect(latest()).toEqual(['n', 'record', { forward: true }]);
      fireEvent.change(record, { target: { value: '' } });
      fireEvent.blur(record);
      expect(latest()).toEqual(['n', 'record', undefined]);
      expect(record).toBeValid();
      const callsBeforeFocus = changed.mock.calls.length;
      fireEvent.blur(screen.getByLabelText('Text'));
      expect(changed).toHaveBeenCalledTimes(callsBeforeFocus);
    });
  }

  it('resynchronizes property fields after an external reset before blur', () => {
    const changed = vi.fn();
    const props = { objectInfo: { generated: meta }, onRename: vi.fn(), onClose: vi.fn(), onParamChange: changed };
    const { rerender } = render(<NodePropertiesDialog {...props}
      node={{ id: 'n', type: 'generated', params: { count: 9, record: { forward: true }, text: 'old' } }} />);
    rerender(<NodePropertiesDialog {...props} node={{ id: 'n', type: 'generated', params: {} }} />);
    expect(screen.getByLabelText('Count')).toHaveValue('');
    expect(screen.getByLabelText('Record')).toHaveValue('');
    expect(screen.getByLabelText('Text')).toHaveValue('');
    fireEvent.blur(screen.getByLabelText('Count'));
    expect(changed).not.toHaveBeenCalled();
  });
});

describe('node properties dialog', () => {
  const tool: NodeMetadata = {
    id: 'tool', display_name: 'Tool', category: 'Utility',
    input_types: { optional: {
      content: { type: 'STRING', default: '', multiline: true },
      ratio: { type: 'FLOAT', default: 0.5, display: 'slider', min: 0, max: 1, step: 0.1 },
    } },
  };
  function dialog(onRename = vi.fn(), onParamChange = vi.fn()) {
    render(<NodePropertiesDialog node={{ id: 'n', type: 'tool', params: {} }} objectInfo={{ tool }}
      onRename={onRename} onClose={vi.fn()} onParamChange={onParamChange} />);
    return { onRename, onParamChange };
  }

  it('renames the node only when the name was changed', () => {
    const { onRename } = dialog();
    const name = screen.getByLabelText('canvas.props.name');
    fireEvent.focus(name);
    fireEvent.blur(name);
    expect(onRename).not.toHaveBeenCalled();
    fireEvent.change(name, { target: { value: 'Tool' } });
    fireEvent.blur(name);
    expect(onRename).not.toHaveBeenCalled();
    fireEvent.change(name, { target: { value: 'Reads QC' } });
    fireEvent.blur(name);
    fireEvent.blur(name);
    expect(onRename).toHaveBeenCalledExactlyOnceWith('n', 'Reads QC');
  });

  it('edits parameters with the controls of the node: a multiline box and a slider', () => {
    const { onParamChange } = dialog();
    const content = screen.getByLabelText('Content');
    expect(content.tagName).toBe('TEXTAREA');
    expect(screen.getByLabelText('Ratio')).toHaveAttribute('type', 'range');
    fireEvent.change(content, { target: { value: 'first\nsecond' } });
    fireEvent.blur(content);
    expect(onParamChange).toHaveBeenCalledExactlyOnceWith('n', 'content', 'first\nsecond');
  });
});

describe('canvas widget edits', () => {
  const widgets: NodeMetadata = {
    id: 'widgets', display_name: 'Widgets', category: 'Utility',
    input_types: { optional: {
      text: { type: 'STRING' }, content: { type: 'STRING', default: '', multiline: true },
      encoding: { type: 'STRING', default: 'utf-8' }, count: { type: 'INT', default: 4 },
      record: { type: 'JSON', default: { keep: true } }, color: { type: 'STRING', default: '#ff0000' },
      slider: { type: 'FLOAT', default: 0.5, display: 'slider', min: 0, max: 1, step: 0.1 },
    } },
  };
  function setup(params: Record<string, unknown> = {}) {
    const changed = vi.fn();
    const actions = { setParam: changed } as unknown as BioNodeActions;
    const view = (next: Record<string, unknown>) => <ReactFlowProvider><BioNodeActionsContext.Provider value={actions}>
      <NodeWidgets nodeId="n" meta={widgets} params={next} linked={[]}
        layers={partitionParams(widgets, next, [], 'all')} expanded={undefined} />
    </BioNodeActionsContext.Provider></ReactFlowProvider>;
    const result = render(view(params));
    return { changed, reset: (next: Record<string, unknown>) => result.rerender(view(next)) };
  }

  it('does not materialize omitted defaults on focus, blur or pointer up', () => {
    const { changed } = setup();
    for (const label of ['Text', 'Content', 'Encoding', 'Count', 'Record', 'Color', 'Slider']) {
      const control = screen.getByLabelText(label);
      fireEvent.focus(control);
      fireEvent.pointerUp(control);
      fireEvent.blur(control);
    }
    expect(changed).not.toHaveBeenCalled();
  });

  it('preserves multiline bytes and commits real multiline edits once', () => {
    const { changed } = setup({ content: 'first\nsecond\n' });
    const content = screen.getByLabelText('Content');
    expect(content.tagName).toBe('TEXTAREA');
    expect(content).toHaveValue('first\nsecond\n');
    fireEvent.blur(content);
    expect(changed).not.toHaveBeenCalled();
    fireEvent.change(content, { target: { value: 'changed\nlast\n' } });
    expect(changed).not.toHaveBeenCalled();
    fireEvent.blur(content);
    fireEvent.blur(content);
    expect(changed).toHaveBeenCalledExactlyOnceWith('n', 'content', 'changed\nlast\n', true);
  });

  it('keeps explicit empty strings and clears optional strings after edits', () => {
    const { changed } = setup({ text: 'old', content: 'old' });
    for (const label of ['Text', 'Content']) {
      fireEvent.change(screen.getByLabelText(label), { target: { value: '' } });
      fireEvent.blur(screen.getByLabelText(label));
    }
    expect(changed.mock.calls).toEqual([['n', 'text', undefined, true], ['n', 'content', '', true]]);
  });

  it('retains numeric parsing and color commits after real edits', () => {
    const { changed } = setup();
    fireEvent.change(screen.getByLabelText('Count'), { target: { value: '7' } });
    fireEvent.blur(screen.getByLabelText('Count'));
    fireEvent.change(screen.getByLabelText('Color'), { target: { value: '#00ff00' } });
    fireEvent.blur(screen.getByLabelText('Color'));
    expect(changed.mock.calls).toEqual([['n', 'count', 7, true], ['n', 'color', '#00ff00', true]]);
  });

  it('does not replace existing values with normalized display values on blur', () => {
    const { changed } = setup({ count: '004', color: 'red', record: { nested: [1, 2] } });
    for (const label of ['Count', 'Color', 'Record']) fireEvent.blur(screen.getByLabelText(label));
    expect(changed).not.toHaveBeenCalled();
  });

  it('rejects invalid JSON and commits a subsequent correction', () => {
    const { changed } = setup();
    const record = screen.getByLabelText('Record');
    fireEvent.change(record, { target: { value: '{broken' } });
    fireEvent.blur(record);
    expect(record).toBeInvalid();
    expect(changed).not.toHaveBeenCalled();
    fireEvent.change(record, { target: { value: '{"correct":true}' } });
    fireEvent.blur(record);
    expect(record).toBeValid();
    expect(changed).toHaveBeenCalledExactlyOnceWith('n', 'record', { correct: true }, true);
  });

  it('clears stale JSON validity after an external reset without committing', () => {
    const { changed, reset } = setup({ record: { original: true } });
    const record = screen.getByLabelText('Record');
    fireEvent.change(record, { target: { value: '{broken' } });
    fireEvent.blur(record);
    expect(record).toBeInvalid();
    reset({ record: { remote: true } });
    fireEvent.blur(record);
    expect(record).toBeValid();
    expect(changed).not.toHaveBeenCalled();
  });

  it('commits sliders once for pointer interaction and on blur for keyboard interaction', () => {
    const { changed } = setup();
    const slider = screen.getByLabelText('Slider');
    fireEvent.change(slider, { target: { value: '0.7' } });
    fireEvent.pointerUp(slider);
    fireEvent.blur(slider);
    expect(changed).toHaveBeenCalledExactlyOnceWith('n', 'slider', 0.7, true);
    fireEvent.change(slider, { target: { value: '0.8' } });
    fireEvent.blur(slider);
    expect(changed).toHaveBeenLastCalledWith('n', 'slider', 0.8, true);
    expect(changed).toHaveBeenCalledTimes(2);
  });

  it('resynchronizes undo, redo and remote edits without committing stale local edits', () => {
    const { changed, reset } = setup({ content: 'original\n' });
    const content = screen.getByLabelText('Content');
    fireEvent.change(content, { target: { value: 'uncommitted' } });
    for (const value of ['remote\n', 'original\n', 'remote\n']) {
      reset({ content: value });
      expect(content).toHaveValue(value);
      fireEvent.blur(content);
    }
    expect(changed).not.toHaveBeenCalled();
  });
});

describe('parameters in layers', () => {
  const catalogue = normalizeObjectInfo(rawMetadata);
  const ops = catalogue.string_operations;
  function body(params: Record<string, unknown>, expanded: ParamsExpanded | undefined, linked: string[] = []) {
    const actions = { setParam: vi.fn(), setParamsExpanded: vi.fn() } as unknown as BioNodeActions;
    const view = (next: Record<string, unknown>, open: ParamsExpanded | undefined) => <ReactFlowProvider>
      <BioNodeActionsContext.Provider value={actions}>
        <NodeWidgets nodeId="n" meta={ops} params={next} linked={linked} layers={partitionParams(ops, next, linked, 'compact')} expanded={open} />
      </BioNodeActionsContext.Provider>
    </ReactFlowProvider>;
    const result = render(view(params, expanded));
    return {
      actions,
      container: result.container,
      rerender: (next: Record<string, unknown>, open: ParamsExpanded | undefined) => result.rerender(view(next, open)),
    };
  }
  const rows = (container: HTMLElement) => Array.from(container.querySelectorAll<HTMLElement>('[data-widget]')).map(row => row.dataset.widget);

  it('shows String Operations as its operation and string and "14 more", which opens the rest in place', () => {
    const { actions, container } = body({ operation: 'concat' }, undefined);
    expect(rows(container)).toEqual(['operation', 'string']);
    const more = screen.getByRole('button', { name: 'canvas.params.more:14' });
    expect(more).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(more);
    expect(actions.setParamsExpanded).toHaveBeenCalledWith('n', 'more');
  });

  it('draws the rest under the open "more" row, and closes it again', () => {
    const { actions, container } = body({ operation: 'concat' }, 'more');
    expect(rows(container)).toHaveLength(16);
    expect(rows(container).slice(0, 3)).toEqual(['operation', 'string', 'string_b']);
    const more = screen.getByRole('button', { name: 'canvas.params.more:14' });
    expect(more).toHaveAttribute('aria-expanded', 'true');
    // The row sits between the shown fields and the opened ones.
    expect(more.closest('.bio-params-toggle-row')!.previousElementSibling).toHaveAttribute('data-widget', 'string');
    fireEvent.click(more);
    expect(actions.setParamsExpanded).toHaveBeenCalledWith('n', undefined);
  });

  it('keeps a parameter the user changed on the node once it is closed again', () => {
    const { rerender, container } = body({ operation: 'replace' }, 'more');
    rerender({ operation: 'replace', count: 2 }, 'more');
    rerender({ operation: 'replace', count: 2 }, undefined);
    expect(rows(container)).toEqual(['operation', 'string', 'count']);
    expect(screen.getByRole('button', { name: 'canvas.params.more:13' })).toBeInTheDocument();
  });

  it('does not move a row while a field of the node has the focus', () => {
    const { rerender, container } = body({ operation: 'replace', count: 2 }, undefined);
    const count = within(container.querySelector<HTMLElement>('[data-widget="count"]')!).getByRole('textbox');
    act(() => count.focus());
    // Set back to its default while the user is in it: the row stays.
    rerender({ operation: 'replace', count: -1 }, undefined);
    expect(rows(container)).toEqual(['operation', 'string', 'count']);
    act(() => count.blur());
    expect(rows(container)).toEqual(['operation', 'string']);
  });

  it('lays the node out afresh when it is closed and opened again with the focus still in it', () => {
    const { rerender, container } = body({ operation: 'replace' }, 'more');
    const count = within(container.querySelector<HTMLElement>('[data-widget="count"]')!).getByRole('textbox');
    act(() => count.focus());
    rerender({ operation: 'replace', count: 2 }, 'more');
    const toggle = screen.getByRole('button', { name: 'canvas.params.more:14' });
    act(() => toggle.focus());
    fireEvent.click(toggle);
    rerender({ operation: 'replace', count: 2 }, undefined);
    expect(rows(container)).toEqual(['operation', 'string', 'count']);
    fireEvent.click(screen.getByRole('button', { name: 'canvas.params.more:13' }));
    rerender({ operation: 'replace', count: 2 }, 'more');
    expect(rows(container).slice(0, 4)).toEqual(['operation', 'string', 'count', 'string_b']);
  });

  it('always shows a linked parameter, with its connection point', () => {
    const { container } = body({ operation: 'concat' }, undefined, ['delimiter']);
    expect(rows(container)).toEqual(['operation', 'string', 'delimiter']);
    expect(container.querySelector('[data-widget="delimiter"] .react-flow__handle[data-port="in:delimiter"]')).not.toBeNull();
  });

  it('opens "Advanced" inside "more"', () => {
    const tool: NodeMetadata = {
      id: 'tool', display_name: 'Tool', category: 'utils',
      input_types: { optional: Object.fromEntries([
        ...['a', 'b', 'c', 'd', 'e'].map(key => [key, { type: 'INT', default: 0 }]),
        ...['x', 'y'].map(key => [key, { type: 'INT', default: 0, advanced: true }]),
      ]) },
    };
    const actions = { setParam: vi.fn(), setParamsExpanded: vi.fn() } as unknown as BioNodeActions;
    const view = (open: ParamsExpanded | undefined) => <ReactFlowProvider><BioNodeActionsContext.Provider value={actions}>
      <NodeWidgets nodeId="n" meta={tool} params={{}} linked={[]} layers={partitionParams(tool, {}, [], 'compact')} expanded={open} />
    </BioNodeActionsContext.Provider></ReactFlowProvider>;
    const { container, rerender } = render(view(undefined));
    expect(screen.getByRole('button', { name: 'canvas.params.more:7' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'canvas.params.advanced:2' })).toBeNull();
    rerender(view('more'));
    expect(rows(container)).toEqual(['a', 'b', 'c', 'd', 'e']);
    fireEvent.click(screen.getByRole('button', { name: 'canvas.params.advanced:2' }));
    expect(actions.setParamsExpanded).toHaveBeenLastCalledWith('n', 'all');
    rerender(view('all'));
    expect(rows(container)).toEqual(['a', 'b', 'c', 'd', 'e', 'x', 'y']);
    fireEvent.click(screen.getByRole('button', { name: 'canvas.params.advanced:2' }));
    expect(actions.setParamsExpanded).toHaveBeenLastCalledWith('n', 'more');
  });

  it('zoomed out, keeps only the connection points of linked parameters', () => {
    const { container } = body({ operation: 'concat', delimiter: '-' }, undefined, ['string']);
    expect(container.querySelectorAll('.react-flow__handle')).toHaveLength(3);
    act(() => getDefaultStore().set(canvasLowDetailAtom, true));
    expect(Array.from(container.querySelectorAll<HTMLElement>('.react-flow__handle')).map(handle => handle.dataset.port)).toEqual(['in:string']);
    act(() => getDefaultStore().set(canvasLowDetailAtom, false));
    expect(container.querySelectorAll('.react-flow__handle')).toHaveLength(3);
  });
});
