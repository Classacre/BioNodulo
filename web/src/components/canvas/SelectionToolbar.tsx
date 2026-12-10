// The one toolbar for what is selected, over the selection, for one node,
// several nodes or a group frame. Every button is a command, so its title,
// shortcut, state and action are the ones the context menu and the palette
// show; More opens the context menu itself. It steps aside while nodes are
// dragged, a selection box is drawn or the title of a selected node is being
// renamed in place (it would lie over the title's field). It stays inside the
// canvas and off a field being typed in (toolbarPlacement): below the
// selection when there is no room above, or when above it would cover a
// frame's title being renamed.
import '../../styles/ux/selection.css';
import { memo, useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode, type RefObject } from 'react';
import { NodeToolbar, Position, useStore, type ReactFlowState } from '@xyflow/react';
import { useAtomValue } from 'jotai';
import { useTranslation } from 'react-i18next';
import { CommandButton } from '../../commands/CommandButton';
import { useCommand } from '../../commands/useCommand';
import { inspectorShownAtom } from '../../features/inspector/inspectorState';
import { measureCanvasCover } from '../../utils/canvasFreeArea';
import { toHexColor } from '../../utils/nodeLayout';
import { isGeneratedRegistryNodeId } from '../../utils/registryNodes';
import Icon from '../ui/Icon';
import Menu, { type MenuItem } from '../ui/Menu';
import { ALIGN_MENU_ITEMS } from './canvasMenus';
import type { GraphNode } from './canvasModel';
import { useTitleEditing } from './InlineTitle';
import { toolbarPlacement, type PopoverAnchor } from './popoverPlacement';
import { editedField } from './hooks/useCanvasResize';

interface ToolButtonProps {
  commandId: string;
  /** What the command acts on; the selection when left out. */
  args?: unknown;
  icon: string;
  /** The tooltip and accessible name; the command's title when left out. */
  label?: string;
  danger?: boolean;
  pressed?: boolean;
  disabled?: boolean;
}

function ToolButton({ commandId, args, icon, label, danger, pressed, disabled }: ToolButtonProps) {
  const { title } = useCommand(commandId);
  const text = label ?? title;
  return (
    <CommandButton
      commandId={commandId}
      args={args}
      label={text}
      aria-label={text}
      aria-pressed={pressed}
      className={danger ? 'danger' : undefined}
      disabled={disabled}
    >
      <Icon name={icon} size={14} />
    </CommandButton>
  );
}

function PopupButton({ icon, label, menuLabel, items }: { icon: string; label: string; menuLabel: string; items: MenuItem[] }) {
  const ref = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  return (
    <>
      <button
        ref={ref}
        type="button"
        title={label}
        aria-label={label}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen(value => !value)}
      >
        <Icon name={icon} size={14} />
      </button>
      {open && <Menu items={items} anchorRef={ref} onClose={() => setOpen(false)} label={menuLabel} className="selection-toolbar-menu" />}
    </>
  );
}

function ColourButton({ color, onChange }: { color: string; onChange: (color: string) => void }) {
  const { t } = useTranslation();
  return (
    <label className="selection-toolbar-colour" title={t('canvas.menu.color')}>
      <span className="selection-toolbar-swatch" style={{ background: color }} aria-hidden />
      <input type="color" aria-label={t('canvas.menu.color')} value={toHexColor(color)} onChange={event => onChange(event.target.value)} />
    </label>
  );
}

interface SelectionToolbarProps {
  /** The selected nodes and frames, boundary panels left out. */
  selectedIds: readonly string[];
  /** Nodes are being dragged. */
  dragging: boolean;
  onColor: (ids: readonly string[], color: string) => void;
  /** Open the context menu of `nodeId` at a point on screen. */
  onMore: (nodeId: string, screen: { x: number; y: number }) => void;
}

const selectionBoxDrawn = (state: ReactFlowState) => state.userSelectionActive;
const cameraKey = (state: ReactFlowState) => state.transform.join(',');

/**
 * Moves the toolbar (the element React Flow places, the parent of `ref`)
 * where toolbarPlacement says, after every pan, zoom, move of the selection
 * and change of the field that has the keyboard.
 */
function useToolbarPlacement(ref: RefObject<HTMLDivElement | null>, selectedIds: readonly string[]) {
  const key = selectedIds.join('\n');
  useStore(cameraKey);
  useStore(useCallback((state: ReactFlowState) => key.split('\n').map(id => {
    const node = state.nodeLookup.get(id);
    return node ? `${node.internals.positionAbsolute.x},${node.internals.positionAbsolute.y},${node.measured.width},${node.measured.height}` : '';
  }).join(';'), [key]));
  const [, setFocusMoves] = useState(0);
  useEffect(() => {
    const moved = () => setFocusMoves(count => count + 1);
    document.addEventListener('focusin', moved);
    document.addEventListener('focusout', moved);
    return () => {
      document.removeEventListener('focusin', moved);
      document.removeEventListener('focusout', moved);
    };
  }, []);
  useLayoutEffect(() => {
    const toolbar = ref.current?.parentElement;
    const host = toolbar?.closest<HTMLElement>('.workflow-canvas-host');
    if (!toolbar || !host) return;
    toolbar.style.translate = '';
    toolbar.style.visibility = '';
    const canvas = host.getBoundingClientRect();
    const local = (rect: DOMRect): PopoverAnchor => ({
      left: rect.left - canvas.left, top: rect.top - canvas.top, right: rect.right - canvas.left, bottom: rect.bottom - canvas.top,
    });
    const nodes = key.split('\n')
      .map(id => host.querySelector(`.react-flow__node[data-id="${CSS.escape(id)}"]`)?.getBoundingClientRect())
      .filter((rect): rect is DOMRect => Boolean(rect && rect.width > 0))
      .map(local);
    if (nodes.length === 0) return;
    const selection = {
      left: Math.min(...nodes.map(box => box.left)), top: Math.min(...nodes.map(box => box.top)),
      right: Math.max(...nodes.map(box => box.right)), bottom: Math.max(...nodes.map(box => box.bottom)),
    };
    const { edges } = measureCanvasCover(host);
    const area = { left: edges.left, top: 0, right: canvas.width - edges.right, bottom: canvas.height };
    const field = editedField(host);
    const marks = Array.from(host.querySelectorAll('.bio-group-node-label, .collab-comment-pin'), element => local(element.getBoundingClientRect()));
    const shift = toolbarPlacement(local(toolbar.getBoundingClientRect()), selection, area, field ? [local(field.getBoundingClientRect())] : [], marks);
    toolbar.style.translate = shift.dx || shift.dy ? `${shift.dx}px ${shift.dy}px` : '';
    toolbar.style.visibility = shift.hidden ? 'hidden' : '';
  });
}

/** The toolbar's buttons, placed by useToolbarPlacement. */
function PlacedButtons({ selectedIds, label, children }: { selectedIds: readonly string[]; label: string; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  useToolbarPlacement(ref, selectedIds);
  return <div ref={ref} role="toolbar" aria-label={label} className="selection-toolbar-buttons">{children}</div>;
}

function SelectionToolbar({ selectedIds, dragging, onColor, onMore }: SelectionToolbarProps) {
  const { t } = useTranslation();
  const boxDrawn = useStore(selectionBoxDrawn);
  const renaming = useTitleEditing(selectedIds);
  const inspectorShown = useAtomValue(inspectorShownAtom);
  // What the first selected node draws (its data keeps its identity while it
  // only moves), so the buttons follow its state.
  const firstId = selectedIds[0];
  const firstType = useStore(useCallback((state: ReactFlowState) => (firstId ? state.nodeLookup.get(firstId)?.type : undefined), [firstId]));
  const firstData = useStore(useCallback((state: ReactFlowState) => (firstId ? state.nodeLookup.get(firstId)?.data : undefined), [firstId]));
  const moreRef = useRef<HTMLButtonElement>(null);
  const g = (firstData as { g?: GraphNode } | undefined)?.g;
  // A lone reroute dot has nothing to rename, run or collapse; Delete and the
  // context menu serve it.
  if (!selectedIds.length || (selectedIds.length === 1 && g?.type === 'reroute')) return null;

  const group = selectedIds.length === 1 && firstType === 'group';
  const colour = (group ? (firstData as { color?: string } | undefined)?.color : g?.color) ?? '#64748b';
  const referenceOnly = Boolean(g && (isGeneratedRegistryNodeId(g.type) || g.meta?.registry_origin?.execution_status === 'definition_only'));
  const more = (
    <button
      ref={moreRef}
      type="button"
      title={t('canvas.toolbar.more')}
      aria-label={t('canvas.toolbar.more')}
      aria-haspopup="menu"
      onClick={() => {
        const box = moreRef.current?.getBoundingClientRect();
        if (box) onMore(selectedIds[0], { x: box.left, y: box.bottom + 4 });
      }}
    >
      <Icon name="more" size={14} />
    </button>
  );
  const colourButton = <ColourButton color={colour} onChange={value => onColor(selectedIds, value)} />;
  // Named by its node, Delete acts on the selected nodes and frames, not on links selected beside them.
  const deleteArgs = { nodeId: selectedIds[0] };

  let buttons: ReactNode;
  if (group) {
    buttons = <>
      <ToolButton commandId="canvas.rename" icon="edit" />
      <ToolButton commandId="canvas.ungroup" icon="ungroup" />
      {colourButton}
      <ToolButton commandId="canvas.delete" args={deleteArgs} icon="trash" danger label={t('canvas.group.deleteFrame')} />
      {more}
    </>;
  } else if (selectedIds.length === 1 && g) {
    buttons = <>
      <ToolButton
        commandId="workflow.runSelected"
        icon="play"
        label={referenceOnly ? t('registry.definitionOnly') : t('canvas.menu.run')}
        disabled={referenceOnly}
      />
      <ToolButton commandId="canvas.rename" icon="edit" />
      <ToolButton commandId="canvas.duplicate" icon="layers" />
      <ToolButton
        commandId="canvas.collapse"
        icon={g.collapsed ? 'chevronDown' : 'chevronUp'}
        label={t(g.collapsed ? 'canvas.menu.expand' : 'canvas.menu.collapse')}
      />
      <ToolButton commandId="canvas.bypass" icon="bypass" pressed={g.bypassed} />
      {colourButton}
      <ToolButton commandId="canvas.delete" args={deleteArgs} icon="trash" danger disabled={g.pinned} />
      <ToolButton commandId="inspector.toggle" icon="info" pressed={inspectorShown} />
      {more}
    </>;
  } else {
    buttons = <>
      <ToolButton commandId="workflow.runSelected" icon="play" />
      <ToolButton commandId="canvas.duplicate" icon="layers" />
      <ToolButton commandId="canvas.group" icon="group" />
      <PopupButton icon="alignLeft" label={t('canvas.toolbar.align')} menuLabel={t('canvas.toolbar.align')} items={ALIGN_MENU_ITEMS} />
      <ToolButton commandId="canvas.bypass" icon="bypass" />
      <ToolButton commandId="canvas.delete" args={deleteArgs} icon="trash" danger />
      {more}
    </>;
  }

  return (
    <NodeToolbar
      nodeId={selectedIds as string[]}
      isVisible={!dragging && !boxDrawn && !renaming}
      position={Position.Top}
      className="bio-node-toolbar selection-toolbar"
    >
      <PlacedButtons selectedIds={selectedIds} label={t('canvas.toolbar.label')}>{buttons}</PlacedButtons>
    </NodeToolbar>
  );
}

export default memo(SelectionToolbar);
