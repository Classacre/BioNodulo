import '../../styles/ux/shell.css';
import '../../styles/ux/tabs.css';
import { memo, useState, useEffect, useLayoutEffect, useRef, type KeyboardEvent as ReactKeyboardEvent } from 'react';
import { useAtomValue } from 'jotai';
import { useTranslation } from 'react-i18next';
import Icon from '../ui/Icon';
import { Menu, type MenuItem } from '../ui/Menu';
import {
  marksTab, saveStateText, useSavingMark, type TabSave,
} from '../../features/workflow/saveState';
import { collabUnansweredAtom } from '../../state/collabSession';
import { isUntitledWorkflowName } from '../../utils/workflowNaming';
import { cutAtStart, EDGE_FADE, revealTab, wholeTabScroll } from './tabStrip';

export interface WorkflowTab {
  id: string;
  name: string;
  /** Where the tab's work is: stored, on its way, or in need of the person. */
  save: TabSave;
}

export interface WorkflowTabsProps {
  tabs: readonly WorkflowTab[];
  active: number;
  onChange: (index: number) => void;
  onClose: (index: number) => void;
  /** Close several tabs at once (to the left, to the right, others). */
  onCloseMany: (ids: string[]) => void;
  onAdd: () => void;
  onRename?: (index: number, name: string) => void;
  onDuplicate?: (index: number) => void;
  onReorder?: (from: number, to: number) => void;
}

// How long the strip keeps an opened tab in view while it settles.
const SETTLE_MS = 2000;

// A transparent image hides the browser's drag ghost: the tabs show the drop place themselves.
let dragImage: HTMLImageElement | null = null;
function transparentDragImage(): HTMLImageElement {
  if (!dragImage) {
    dragImage = new Image();
    dragImage.src = 'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7';
  }
  return dragImage;
}

/** The actions a tab's save state offers, by command, for that tab. */
function saveActions(tab: WorkflowTab): MenuItem[] {
  const args = { id: tab.id };
  switch (tab.save.state) {
    case 'conflict':
    case 'stale':
      return [
        { key: 'load-latest', commandId: 'workflow.loadLatest', args },
        { key: 'save-mine', commandId: 'workflow.saveMineAsCopy', args },
      ];
    case 'gone':
      return [{ key: 'save-mine', commandId: 'workflow.saveMineAsCopy', args }];
    case 'error':
      return tab.save.where === 'local' ? [{ key: 'save-copy', commandId: 'workflow.saveCopy', args }] : [];
    default:
      return [];
  }
}

function WorkflowTabs({ tabs, active, onChange, onClose, onCloseMany, onAdd, onRename, onDuplicate, onReorder }: WorkflowTabsProps) {
  const { t } = useTranslation();
  // Menu, rename target and keyboard focus are held by tab id: indices shift
  // when tabs close, reorder, or arrive from a cloud restore meanwhile.
  const [menu, setMenu] = useState<string | null>(null);
  const [renaming, setRenaming] = useState<{ id: string; name: string } | null>(null);
  const [focused, setFocused] = useState<string | null>(null);
  const [dragIndex, setDragIndex] = useState<number | null>(null);
  const [dragOverIndex, setDragOverIndex] = useState<number | null>(null);
  const renameRef = useRef<HTMLInputElement>(null);
  const stripRef = useRef<HTMLDivElement>(null);
  const itemRefs = useRef<Array<HTMLDivElement | null>>([]);
  const tabRefs = useRef<Array<HTMLDivElement | null>>([]);
  const menuAnchor = useRef<HTMLElement | null>(null);
  const [overflow, setOverflow] = useState<{ left: boolean; right: boolean }>({ left: false, right: false });
  // The places in the strip whose tab is cut at its start: its close button
  // would show without its name.
  const [cut, setCut] = useState<readonly boolean[]>([]);

  useEffect(() => {
    if (renaming) renameRef.current?.focus();
  }, [renaming]);

  // Track left/right overflow so we know when to show the scroll arrows. A
  // scroll button that appears takes its width from the strip: the open tab
  // is brought back into what is left. Right after a tab is opened the strip
  // is still settling (the scroll buttons appear, the web font arrives and
  // changes the tabs' widths), so for a moment the open tab is also kept in
  // view when its tabs change size, unless the person moves the strip.
  const activeRef = useRef(active);
  activeRef.current = active;
  const settlingUntil = useRef(0);
  const revealActive = (behavior: ScrollBehavior = 'auto') => {
    itemRefs.current[activeRef.current]?.scrollIntoView?.({ block: 'nearest', inline: 'nearest', behavior });
  };
  // The tab being renamed stays wholly in view while its field grows with
  // the name, clear of the strip's fading ends: the letters at the caret
  // never fade out.
  const renamingId = renaming?.id;
  const renamingName = renaming?.name;
  useLayoutEffect(() => {
    const node = stripRef.current;
    const index = tabs.findIndex(tab => tab.id === renamingId);
    if (!node || index < 0) return;
    settlingUntil.current = 0;
    const delta = revealTab(node.getBoundingClientRect(), [...node.children].map(item => item.getBoundingClientRect()), index, EDGE_FADE);
    if (delta) node.scrollLeft += delta;
  }, [renamingId, renamingName, tabs]);
  useEffect(() => {
    const node = stripRef.current;
    if (!node) return;
    const update = () => {
      const left = node.scrollLeft > 2;
      const right = node.scrollWidth - node.clientWidth - node.scrollLeft > 2;
      setOverflow(prev => (prev.left === left && prev.right === right ? prev : { left, right }));
      const next = cutAtStart(node.getBoundingClientRect(), [...node.children].map(item => item.getBoundingClientRect()));
      setCut(prev => (prev.length === next.length && prev.every((value, index) => value === next[index]) ? prev : next));
    };
    update();
    node.addEventListener('scroll', update);
    let width = node.clientWidth;
    const observer = new ResizeObserver(() => {
      update();
      const resized = node.clientWidth !== width;
      width = node.clientWidth;
      if (resized || Date.now() < settlingUntil.current) revealActive();
    });
    observer.observe(node);
    for (const item of node.children) observer.observe(item);
    const letGo = () => { settlingUntil.current = 0; };
    const events = ['wheel', 'touchstart', 'pointerdown', 'focusin'] as const;
    for (const type of events) node.addEventListener(type, letGo, { passive: true });
    return () => {
      node.removeEventListener('scroll', update);
      for (const type of events) node.removeEventListener(type, letGo);
      observer.disconnect();
    };
  }, [tabs.length]);

  // Bring the active tab into view when the active index changes; at once
  // when the strip first shows (a smooth scroll would aim at the room the
  // strip had when it began). An effect run again for the same tab (React's
  // development check does that) changes nothing.
  const scrolledTo = useRef<number | null>(null);
  useEffect(() => {
    if (scrolledTo.current === active) return;
    const first = scrolledTo.current === null;
    scrolledTo.current = active;
    settlingUntil.current = Date.now() + SETTLE_MS;
    revealActive(first ? 'auto' : 'smooth');
  }, [active]);

  const scrollByTab = (direction: -1 | 1) => {
    const node = stripRef.current;
    if (!node) return;
    settlingUntil.current = 0;
    const delta = wholeTabScroll(node.getBoundingClientRect(), [...node.children].map(item => item.getBoundingClientRect()), direction, EDGE_FADE);
    if (delta) node.scrollBy({ left: delta, behavior: 'smooth' });
  };

  const displayName = (name: string) => (isUntitledWorkflowName(name) ? t('common.untitled') : name);

  const handleRenameSubmit = () => {
    const index = renaming ? tabs.findIndex(tab => tab.id === renaming.id) : -1;
    if (renaming && onRename && index >= 0) {
      const name = renaming.name.trim();
      if (name) onRename(index, name);
    }
    setRenaming(null);
  };

  const menuIndex = menu ? tabs.findIndex(tab => tab.id === menu) : -1;
  const closeMany = (ids: string[]) => {
    if (ids.length) onCloseMany(ids);
  };
  const openMenu = (index: number) => {
    menuAnchor.current = itemRefs.current[index];
    setMenu(tabs[index].id);
  };

  // The strip is one stop of the Tab key: the open tab, or the one the arrow
  // keys moved to. The arrow keys move between tabs; Enter or Space opens one.
  const focusedIndex = focused ? tabs.findIndex(tab => tab.id === focused) : -1;
  const stopIndex = focusedIndex >= 0 ? focusedIndex : active;
  const focusTab = (index: number) => {
    const next = (index + tabs.length) % tabs.length;
    setFocused(tabs[next].id);
    tabRefs.current[next]?.focus();
  };
  const onTabKeyDown = (event: ReactKeyboardEvent<HTMLDivElement>, index: number) => {
    const handled = (() => {
      switch (event.key) {
        case 'ArrowRight': focusTab(index + 1); return true;
        case 'ArrowLeft': focusTab(index - 1); return true;
        case 'Home': focusTab(0); return true;
        case 'End': focusTab(tabs.length - 1); return true;
        case 'Enter':
        case ' ': onChange(index); return true;
        case 'F2':
          if (onRename) setRenaming({ id: tabs[index].id, name: displayName(tabs[index].name) });
          return true;
        case 'Delete':
          // The last tab stays; the key is the tab's even then.
          if (tabs.length > 1) onClose(index);
          return true;
        case 'ContextMenu': openMenu(index); return true;
        case 'F10':
          if (!event.shiftKey) return false;
          openMenu(index);
          return true;
        default: return false;
      }
    })();
    if (!handled) return;
    // The key was the tab's: no editor shortcut on it (F2 renames a node, Delete deletes one).
    event.preventDefault();
    event.stopPropagation();
  };

  const handleDragStart = (e: React.DragEvent, index: number) => {
    setDragIndex(index);
    e.dataTransfer.effectAllowed = 'move';
    e.dataTransfer.setDragImage(transparentDragImage(), 0, 0);
  };

  const handleDragOver = (e: React.DragEvent, index: number) => {
    e.preventDefault();
    if (dragIndex === null || dragIndex === index) return;
    setDragOverIndex(index);
  };

  const handleDrop = (e: React.DragEvent, index: number) => {
    e.preventDefault();
    if (dragIndex !== null && dragIndex !== index) onReorder?.(dragIndex, index);
    setDragIndex(null);
    setDragOverIndex(null);
  };

  const handleDragEnd = () => {
    setDragIndex(null);
    setDragOverIndex(null);
  };

  const menuTab = menuIndex >= 0 ? tabs[menuIndex] : null;
  const actions = menuTab ? saveActions(menuTab) : [];

  // The scroll buttons and "+" sit beside the scrolling strip, not in it:
  // they never cover a tab's name, and "+" is on screen however many tabs
  // are open. Both scroll buttons stay while the strip overflows, the one
  // with nothing more on its side disabled: a button that came and went
  // would change the strip's width, and with it what the strip shows.
  const scrolling = overflow.left || overflow.right;
  const fade = overflow.left && overflow.right ? 'both' : overflow.left ? 'start' : overflow.right ? 'end' : undefined;
  return (
    <div className="workflow-tabs">
      {scrolling && (
        <button
          className="wf-tab wf-tab-scroll"
          onClick={() => scrollByTab(-1)}
          disabled={!overflow.left}
          title={t('workflowTabs.scrollLeft')}
          aria-label={t('workflowTabs.scrollLeft')}
        >
          <Icon name="chevronLeft" size={14} />
        </button>
      )}
      <div className="workflow-tabs-strip" ref={stripRef} role="tablist" aria-label={t('workflowTabs.listLabel')} data-fade={fade}>
        {tabs.map((tab, i) => (
          <WorkflowTabItem
            key={tab.id}
            tab={tab}
            name={displayName(tab.name)}
            active={i === active}
            tabStop={i === stopIndex}
            closable={tabs.length > 1}
            cutAtStart={cut[i] === true}
            dragging={dragIndex === i}
            dragOver={dragOverIndex === i}
            draggable={Boolean(onReorder)}
            itemRef={el => { itemRefs.current[i] = el; }}
            tabRef={el => { tabRefs.current[i] = el; }}
            rename={renaming?.id === tab.id ? {
              ref: renameRef,
              value: renaming.name,
              onChange: name => setRenaming({ id: tab.id, name }),
              onSubmit: handleRenameSubmit,
              onCancel: () => setRenaming(null),
            } : null}
            onSelect={() => { setMenu(null); onChange(i); }}
            onClose={() => onClose(i)}
            onStartRename={() => setRenaming({ id: tab.id, name: displayName(tab.name) })}
            onMenu={() => openMenu(i)}
            onFocus={() => setFocused(tab.id)}
            onKeyDown={event => onTabKeyDown(event, i)}
            onDragStart={e => handleDragStart(e, i)}
            onDragOver={e => handleDragOver(e, i)}
            onDrop={e => handleDrop(e, i)}
            onDragEnd={handleDragEnd}
          />
        ))}
      </div>
      {scrolling && (
        <button
          className="wf-tab wf-tab-scroll"
          onClick={() => scrollByTab(1)}
          disabled={!overflow.right}
          title={t('workflowTabs.scrollRight')}
          aria-label={t('workflowTabs.scrollRight')}
        >
          <Icon name="chevronRight" size={14} />
        </button>
      )}
      <button className="wf-tab wf-tab-add" onClick={onAdd} title={t('topbar.newWorkflow')} aria-label={t('workflowTabs.newWorkflowTab')}>
        <Icon name="plus" size={14} />
      </button>

      {menuTab && (
        <Menu
          anchorRef={menuAnchor}
          label={t('workflowTabs.menuLabel', { name: displayName(menuTab.name) })}
          onClose={() => setMenu(null)}
          items={[
            ...(actions.length ? [...actions, { key: 'sep-save', kind: 'separator' as const }] : []),
            ...(onRename ? [{ key: 'rename', label: t('workflowTabs.rename'), hint: 'F2', onClick: () => setRenaming({ id: menuTab.id, name: displayName(menuTab.name) }) }] : []),
            ...(onDuplicate ? [{ key: 'duplicate', label: t('common.duplicate'), onClick: () => onDuplicate(menuIndex) }] : []),
            { key: 'sep', kind: 'separator' },
            { key: 'close', label: t('topbar.closeTab'), disabled: tabs.length < 2, onClick: () => onClose(menuIndex) },
            { key: 'close-left', label: t('workflowTabs.closeTabsLeft'), disabled: menuIndex === 0, onClick: () => closeMany(tabs.slice(0, menuIndex).map(tab => tab.id)) },
            { key: 'close-right', label: t('workflowTabs.closeTabsRight'), disabled: menuIndex === tabs.length - 1, onClick: () => closeMany(tabs.slice(menuIndex + 1).map(tab => tab.id)) },
            { key: 'close-others', label: t('topbar.closeOtherTabs'), disabled: tabs.length < 2, onClick: () => closeMany(tabs.filter(tab => tab.id !== menuTab.id).map(tab => tab.id)) },
            { key: 'sep-reopen', kind: 'separator' },
            { key: 'reopen', commandId: 'tabs.reopenClosed' },
            { key: 'recently-closed', commandId: 'tabs.recentlyClosed' },
          ]}
        />
      )}
    </div>
  );
}

interface TabItemProps {
  tab: WorkflowTab;
  name: string;
  active: boolean;
  /** The tab the Tab key stops at in the strip. */
  tabStop: boolean;
  closable: boolean;
  /** Part of the tab is before the start of what the strip shows: its close button cannot be pressed. */
  cutAtStart: boolean;
  dragging: boolean;
  dragOver: boolean;
  draggable: boolean;
  itemRef: (el: HTMLDivElement | null) => void;
  tabRef: (el: HTMLDivElement | null) => void;
  rename: {
    ref: React.RefObject<HTMLInputElement | null>;
    value: string;
    onChange: (name: string) => void;
    onSubmit: () => void;
    onCancel: () => void;
  } | null;
  onSelect: () => void;
  onClose: () => void;
  onStartRename: () => void;
  onMenu: () => void;
  onFocus: () => void;
  onKeyDown: (event: ReactKeyboardEvent<HTMLDivElement>) => void;
  onDragStart: (e: React.DragEvent) => void;
  onDragOver: (e: React.DragEvent) => void;
  onDrop: (e: React.DragEvent) => void;
  onDragEnd: () => void;
}

/**
 * One tab: the tab itself (its name, and the mark of its save state) and,
 * beside it, its close button. A middle click closes it, a double click or F2
 * renames it, the context menu opens below it.
 */
function WorkflowTabItem({
  tab, name, active, tabStop, closable, cutAtStart, dragging, dragOver, draggable, itemRef, tabRef, rename,
  onSelect, onClose, onStartRename, onMenu, onFocus, onKeyDown, onDragStart, onDragOver, onDrop, onDragEnd,
}: TabItemProps) {
  const { t, i18n } = useTranslation();
  const attention = marksTab(tab.save.state);
  const savingMark = useSavingMark(tab.save.state);
  const stateText = saveStateText(tab.save, t, i18n.language);
  // A room's first sync waits for the person's answer about this tab: marked
  // on the tab itself, also while another tab is on screen.
  const question = useAtomValue(collabUnansweredAtom).includes(tab.id);
  const described = question || tab.save.state !== 'saved';
  const describedBy = `wf-tab-state-${tab.id}`;
  return (
    <div
      ref={itemRef}
      role="presentation"
      className={`wf-tab${active ? ' active' : ''}${dragOver ? ' drag-over' : ''}${dragging ? ' dragging' : ''}${attention || question ? ' needs-attention' : ''}`}
      data-cut={cutAtStart ? 'start' : undefined}
      title={`${name}\n${question ? `${t('collab.badgeAnswerNeeded')} · ` : ''}${stateText}`}
      draggable={draggable && !rename}
      onDragStart={onDragStart}
      onDragOver={onDragOver}
      onDrop={onDrop}
      onDragEnd={onDragEnd}
      onClick={onSelect}
      onDoubleClick={onStartRename}
      onMouseDown={e => { if (e.button === 1) { e.preventDefault(); if (closable && !cutAtStart) onClose(); } }}
      onContextMenu={e => { e.preventDefault(); onMenu(); }}
    >
      {rename ? (
        <input
          ref={rename.ref}
          className="text-input wf-tab-rename"
          aria-label={t('workflowTabs.rename')}
          value={rename.value}
          onChange={e => rename.onChange(e.target.value)}
          onBlur={rename.onSubmit}
          onKeyDown={e => {
            if (e.key === 'Enter') rename.onSubmit();
            if (e.key === 'Escape') { e.preventDefault(); rename.onCancel(); }
            e.stopPropagation();
          }}
          onClick={e => e.stopPropagation()}
          onDoubleClick={e => e.stopPropagation()}
        />
      ) : (
        <div
          ref={tabRef}
          role="tab"
          className="wf-tab-label"
          tabIndex={tabStop ? 0 : -1}
          aria-selected={active}
          aria-describedby={described ? describedBy : undefined}
          onFocus={onFocus}
          onKeyDown={onKeyDown}
        >
          {question && <span className="wf-tab-question" aria-hidden="true"><Icon name="info" size={11} /></span>}
          {attention && <span className="wf-tab-dirty" aria-hidden="true" />}
          {!attention && savingMark && <span className="wf-tab-saving" aria-hidden="true" />}
          <span>{name}</span>
        </div>
      )}
      {described && (
        <span id={describedBy} className="wf-tab-state">
          {[question ? t('collab.badgeAnswerNeeded') : '', tab.save.state === 'saved' ? '' : stateText].filter(Boolean).join(' · ')}
        </span>
      )}
      {closable && (
        <button
          type="button"
          className="wf-tab-close"
          tabIndex={-1}
          disabled={cutAtStart}
          aria-label={t('workflowTabs.closeNamed', { name })}
          onClick={e => { e.stopPropagation(); onClose(); }}
          onDoubleClick={e => e.stopPropagation()}
        >
          <Icon name="close" size={12} />
        </button>
      )}
    </div>
  );
}

// Drawn again only when a tab, the open tab or a handler changes, not on an edit of the open workflow.
export default memo(WorkflowTabs);
