import { act, fireEvent, render, screen } from '@testing-library/react';
import { Profiler } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import InlineTitle, { startTitleEdit } from '../components/canvas/InlineTitle';
import { setLanguage } from '../i18n';

describe('renaming a title in place', () => {
  beforeEach(() => setLanguage('en'));

  function renderTitle(title = 'Trim reads', onCommit = vi.fn()) {
    const view = render(<div className="bio-node-header"><InlineTitle nodeId="n1" title={title} className="bio-node-title" onCommit={onCommit} /></div>);
    return { view, onCommit };
  }

  const field = () => screen.getByRole('textbox', { name: 'Title' });

  it('turns the title into a field on a double-click, with the whole title selected, and keeps the new title on Enter', () => {
    const { onCommit } = renderTitle();
    fireEvent.doubleClick(screen.getByText('Trim reads'));

    expect(field()).toHaveFocus();
    expect(field()).toHaveValue('Trim reads');
    expect([(field() as HTMLInputElement).selectionStart, (field() as HTMLInputElement).selectionEnd]).toEqual([0, 10]);
    expect(field()).toHaveClass('nodrag', 'nopan');
    fireEvent.change(field(), { target: { value: '  Trim the reads  ' } });
    fireEvent.keyDown(field(), { key: 'Enter' });

    expect(onCommit).toHaveBeenCalledExactlyOnceWith('Trim the reads');
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
  });

  it('keeps the old title on Escape, and does not let Escape reach the canvas', () => {
    const { onCommit } = renderTitle();
    const canvasKeys = vi.fn();
    window.addEventListener('keydown', canvasKeys);
    try {
      fireEvent.doubleClick(screen.getByText('Trim reads'));
      fireEvent.change(field(), { target: { value: 'Something else' } });
      fireEvent.keyDown(field(), { key: 'Escape' });
    } finally {
      window.removeEventListener('keydown', canvasKeys);
    }

    expect(onCommit).not.toHaveBeenCalled();
    expect(canvasKeys).not.toHaveBeenCalled();
    expect(screen.getByText('Trim reads')).toBeInTheDocument();
  });

  it('keeps the new title when the field loses focus, asks for the default title when emptied, and does nothing when unchanged', () => {
    const { onCommit } = renderTitle();
    act(() => startTitleEdit('n1'));
    fireEvent.change(field(), { target: { value: 'Blurred' } });
    fireEvent.blur(field());
    expect(onCommit).toHaveBeenLastCalledWith('Blurred');

    act(() => startTitleEdit('n1'));
    fireEvent.change(field(), { target: { value: '   ' } });
    fireEvent.keyDown(field(), { key: 'Enter' });
    expect(onCommit).toHaveBeenLastCalledWith('');

    act(() => startTitleEdit('n1'));
    fireEvent.keyDown(field(), { key: 'Enter' });
    expect(onCommit).toHaveBeenCalledTimes(2);
  });

  it('opens from outside (F2, Rename) and re-renders only the title being edited', () => {
    const commits: string[] = [];
    render(<>
      <Profiler id="first" onRender={id => commits.push(id)}>
        <InlineTitle nodeId="first" title="First" className="bio-node-title" onCommit={vi.fn()} />
      </Profiler>
      <Profiler id="second" onRender={id => commits.push(id)}>
        <InlineTitle nodeId="second" title="Second" className="bio-node-title" onCommit={vi.fn()} />
      </Profiler>
    </>);
    commits.length = 0;

    act(() => startTitleEdit('second'));

    expect(field()).toHaveValue('Second');
    expect(screen.getByText('First')).toBeInTheDocument();
    expect(commits).toEqual(['second']);
  });

  it('stops a double-click on the title from reaching the node (which would enter a subgraph)', () => {
    const onNodeDoubleClick = vi.fn();
    render(<div onDoubleClick={onNodeDoubleClick}><InlineTitle nodeId="n2" title="Subgraph" className="bio-node-title" onCommit={vi.fn()} /></div>);
    fireEvent.doubleClick(screen.getByText('Subgraph'));
    expect(onNodeDoubleClick).not.toHaveBeenCalled();
    fireEvent.doubleClick(field());
    expect(onNodeDoubleClick).not.toHaveBeenCalled();
  });
});
