import '../../styles/ux/shell.css';
import { useState, useEffect, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import Icon from '../ui/Icon';
import ContextMenu from '../ui/ContextMenu';
import { isUntitledWorkflowName } from '../../utils/workflowNaming';

export interface WorkflowTab {
  id: string;
  name: string;
  /** Unsaved changes; rendered with a small dot. */
  dirty: boolean;
}

interface WorkflowTabsProps {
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

export default function WorkflowTabs({ tabs, active, onChange, onClose, onCloseMany, onAdd, onRename, onDuplicate, onReorder }: WorkflowTabsProps) {
  const { t } = useTranslation();
  // Menu and rename target are held by tab id: indices shift when tabs close,
  // reorder, or arrive from a cloud restore while the menu is open.
  const [menu, setMenu] = useState<{ x: number; y: number; id: string } | null>(null);
  const [renaming, setRenaming] = useState<{ id: string; name: string } | null>(null);
  const [dragIndex, setDragIndex] = useState<number | null>(null);
  const [dragOverIndex, setDragOverIndex] = useState<number | null>(null);
  const renameRef = useRef<HTMLInputElement>(null);
  const stripRef = useRef<HTMLDivElement>(null);
  const tabRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const [overflow, setOverflow] = useState<{ left: boolean; right: boolean }>({ left: false, right: false });

  useEffect(() => {
    if (renaming) renameRef.current?.focus();
  }, [renaming]);

  // Track left/right overflow so we know when to show the scroll arrows. A
  // scroll button that appears takes its width from the strip: the open tab
  // is brought back into what is left.
  const activeRef = useRef(active);
  activeRef.current = active;
  useEffect(() => {
    const node = stripRef.current;
    if (!node) return;
    const update = () => {
      const left = node.scrollLeft > 2;
      const right = node.scrollWidth - node.clientWidth - node.scrollLeft > 2;
      setOverflow(prev => (prev.left === left && prev.right === right ? prev : { left, right }));
    };
    update();
    node.addEventListener('scroll', update);
    let width = node.clientWidth;
    const observer = new ResizeObserver(() => {
      update();
      if (node.clientWidth === width) return;
      width = node.clientWidth;
      tabRefs.current[activeRef.current]?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' });
    });
    observer.observe(node);
    return () => {
      node.removeEventListener('scroll', update);
      observer.disconnect();
    };
  }, [tabs.length]);

  // Bring the active tab into view when the active index changes.
  useEffect(() => {
    const el = tabRefs.current[active];
    if (el?.scrollIntoView) el.scrollIntoView({ block: 'nearest', inline: 'nearest', behavior: 'smooth' });
  }, [active]);

  const scrollBy = (delta: number) => {
    stripRef.current?.scrollBy({ left: delta, behavior: 'smooth' });
  };

  const handleRenameSubmit = () => {
    const index = renaming ? tabs.findIndex(tab => tab.id === renaming.id) : -1;
    if (renaming && onRename && index >= 0) {
      const name = renaming.name.trim();
      if (name) onRename(index, name);
    }
    setRenaming(null);
  };

  const menuIndex = menu ? tabs.findIndex(tab => tab.id === menu.id) : -1;
  const closeMany = (ids: string[]) => {
    if (ids.length) onCloseMany(ids);
  };

  const handleDragStart = (e: React.DragEvent, index: number) => {
    setDragIndex(index);
    e.dataTransfer.effectAllowed = 'move';
    // Hide the default ghost image by using a transparent image
    const img = new Image();
    img.src = 'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7';
    e.dataTransfer.setDragImage(img, 0, 0);
  };

  const handleDragOver = (e: React.DragEvent, index: number) => {
    e.preventDefault();
    if (dragIndex === null || dragIndex === index) return;
    setDragOverIndex(index);
  };

  const handleDrop = (e: React.DragEvent, index: number) => {
    e.preventDefault();
    if (dragIndex === null || dragIndex === index) {
      setDragIndex(null);
      setDragOverIndex(null);
      return;
    }
    if (onReorder) {
      onReorder(dragIndex, index);
    }
    setDragIndex(null);
    setDragOverIndex(null);
  };

  const handleDragEnd = () => {
    setDragIndex(null);
    setDragOverIndex(null);
  };

  const displayName = (name: string) => (isUntitledWorkflowName(name) ? t('common.untitled') : name);

  // The scroll buttons and "+" sit beside the scrolling strip, not in it:
  // they never cover a tab's name, and "+" is on screen however many tabs
  // are open.
  return (
    <div className="workflow-tabs">
      {overflow.left && (
        <button
          className="wf-tab wf-tab-scroll"
          onClick={() => scrollBy(-160)}
          title={t('workflowTabs.scrollLeft')}
          aria-label={t('workflowTabs.scrollLeft')}
        >
          <Icon name="chevronLeft" size={14} />
        </button>
      )}
      <div className="workflow-tabs-strip" ref={stripRef}>
      {tabs.map((tab, i) => (
        <button
          key={tab.id}
          ref={el => { tabRefs.current[i] = el; }}
          className={`wf-tab ${i === active ? 'active' : ''} ${dragOverIndex === i ? 'drag-over' : ''}`}
          draggable={!!onReorder}
          onDragStart={e => handleDragStart(e, i)}
          onDragOver={e => handleDragOver(e, i)}
          onDrop={e => handleDrop(e, i)}
          onDragEnd={handleDragEnd}
          onClick={() => onChange(i)}
          onMouseDown={e => { if (e.button === 1) { e.preventDefault(); onClose(i); } }}
          onContextMenu={e => { e.preventDefault(); setMenu({ x: e.clientX, y: e.clientY, id: tab.id }); }}
          style={{ opacity: dragIndex === i ? 0.4 : 1 }}
        >
          {renaming && renaming.id === tab.id ? (
            <input
              ref={renameRef}
              className="text-input"
              style={{ width: 120, fontSize: 12, padding: '2px 6px' }}
              value={renaming.name}
              onChange={e => setRenaming({ id: tab.id, name: e.target.value })}
              onBlur={handleRenameSubmit}
              onKeyDown={e => { if (e.key === 'Enter') handleRenameSubmit(); if (e.key === 'Escape') setRenaming(null); }}
              onClick={e => e.stopPropagation()}
            />
          ) : (
            <span onDoubleClick={() => setRenaming({ id: tab.id, name: displayName(tab.name) })}>
              {tab.dirty && (
                <span
                  className="wf-tab-dirty"
                  aria-label={t('dialogs.unsavedChangesTitle')}
                  title={t('dialogs.unsavedChangesTitle')}
                />
              )}
              {displayName(tab.name)}
            </span>
          )}
          {tabs.length > 1 && (
            <span className="wf-tab-close" onClick={e => { e.stopPropagation(); onClose(i); }}>
              <Icon name="close" size={12} />
            </span>
          )}
        </button>
      ))}
      </div>
      {overflow.right && (
        <button
          className="wf-tab wf-tab-scroll"
          onClick={() => scrollBy(160)}
          title={t('workflowTabs.scrollRight')}
          aria-label={t('workflowTabs.scrollRight')}
        >
          <Icon name="chevronRight" size={14} />
        </button>
      )}
      <button className="wf-tab wf-tab-add" onClick={onAdd} title={t('topbar.newWorkflow')} aria-label={t('workflowTabs.newWorkflowTab')}>
        <Icon name="plus" size={14} />
      </button>

      {menu && menuIndex >= 0 && (
        <ContextMenu
          x={menu.x}
          y={menu.y}
          onClose={() => setMenu(null)}
          items={[
            { key: 'rename', label: t('workflowTabs.rename'), onClick: () => setRenaming({ id: menu.id, name: displayName(tabs[menuIndex].name) }) },
            ...(onDuplicate ? [{ key: 'duplicate', label: t('common.duplicate'), onClick: () => onDuplicate(menuIndex) }] : []),
            { key: 'sep', kind: 'separator' },
            { key: 'close', label: t('topbar.closeTab'), onClick: () => onClose(menuIndex) },
            { key: 'close-left', label: t('workflowTabs.closeTabsLeft'), onClick: () => closeMany(tabs.slice(0, menuIndex).map(tab => tab.id)) },
            { key: 'close-right', label: t('workflowTabs.closeTabsRight'), onClick: () => closeMany(tabs.slice(menuIndex + 1).map(tab => tab.id)) },
            { key: 'close-others', label: t('topbar.closeOtherTabs'), onClick: () => closeMany(tabs.filter(tab => tab.id !== menu.id).map(tab => tab.id)) },
          ]}
        />
      )}
    </div>
  );
}
