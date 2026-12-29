// The one popup menu: canvas and file context menus, the Run options menu,
// tab and environment menus, the Nodes panel's Browse more menu. It renders
// in document.body (a panel that contains its layout would otherwise trap a
// fixed-position menu), opens at a point or under a trigger and stays inside
// the window. Arrow keys, Home and End move between its controls, Escape
// closes it and gives focus back (in a submenu: that submenu, back to its row),
// a press outside closes it.
//
// Items are data. An item can name a command instead of carrying its own label
// and handler: it then shows the command's title and shortcut, hides with it
// and runs it, with the item's arguments.

import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type CSSProperties,
  type KeyboardEvent as ReactKeyboardEvent,
  type ReactNode,
  type RefObject,
} from 'react';
import { createPortal } from 'react-dom';
import { useCommand } from '../../commands/useCommand';
import Icon from './Icon';

export type MenuItemKind = 'action' | 'checkbox' | 'radio' | 'separator' | 'label' | 'custom';

export interface MenuItem {
  key: string;
  /** 'action' when left out. */
  kind?: MenuItemKind;
  label?: string;
  /** Name of an SVG glyph in the shared Icon registry (see ui/Icon.tsx). */
  icon?: string;
  /** Text at the end of the row, such as a shortcut. Shown only: it is not part of the row's name. */
  hint?: string;
  /** The row's key binding in aria-keyshortcuts form; a command item takes its command's. */
  keyShortcuts?: string;
  onClick?: () => void;
  /** A registered command: its title, shortcut, visibility, state and action fill what the item leaves out. */
  commandId?: string;
  /** Passed to the command when the item runs it, such as the node a context menu was opened on. */
  args?: unknown;
  danger?: boolean;
  /** Checkbox and radio items. */
  checked?: boolean;
  disabled?: boolean;
  /** Leave the menu open after the item ran (steppers, toggles that preview). */
  keepOpen?: boolean;
  /** Nested items: the row opens a submenu. */
  children?: MenuItem[];
  /** 'custom' rows: any content; its buttons join the arrow-key order. */
  render?: () => ReactNode;
}

interface MenuProps {
  items: MenuItem[];
  onClose: () => void;
  /** Open at this point (a context menu). */
  at?: { x: number; y: number };
  /** Or under this element (a menu button). Presses on it are left to its own toggle. */
  anchorRef?: RefObject<HTMLElement | null>;
  /** Which edge of the anchor the menu lines up with. */
  align?: 'start' | 'end';
  /** Which control takes focus when the menu opens. */
  initialFocus?: 'first' | 'last' | 'none';
  label?: string;
  className?: string;
}

const GAP = 4;
/** Space kept between a menu and the window's edges. */
const MARGIN = 8;
const SUBMENU_WIDTH = 210;

function ownControls(surface: HTMLElement): HTMLElement[] {
  return Array.from(surface.querySelectorAll<HTMLElement>('button:not(:disabled)'))
    .filter(control => control.closest('[role="menu"]') === surface);
}

function focusControl(surface: HTMLElement | null, which: 'first' | 'last'): void {
  if (!surface) return;
  const controls = ownControls(surface);
  (which === 'first' ? controls[0] : controls[controls.length - 1])?.focus({ preventScroll: true });
}

/**
 * Where a menu of this size opens. At a point (a context menu): below and to
 * the right of it, or above and to the left where the window has no room on
 * that side, as a menu of the system does. Under a trigger: below it, or above
 * when only that fits. Always inside the window, MARGIN clear of its edges.
 * The size is the laid-out one: the opening animation scales what is drawn.
 */
function placeMenu(menu: HTMLElement, at: { x: number; y: number } | undefined, anchor: HTMLElement | null, align: 'start' | 'end') {
  const width = menu.offsetWidth;
  const height = menu.offsetHeight;
  const roomRight = (x: number) => x + width <= window.innerWidth - MARGIN;
  const roomBelow = (y: number) => y + height <= window.innerHeight - MARGIN;
  let x = at?.x ?? 0;
  let y = at?.y ?? 0;
  if (anchor) {
    const rect = anchor.getBoundingClientRect();
    x = align === 'end' ? rect.right - width : rect.left;
    y = rect.bottom + GAP;
    if (!roomBelow(y) && rect.top - GAP - height >= MARGIN) y = rect.top - GAP - height;
  } else if (at) {
    if (!roomRight(x) && x - width >= MARGIN) x -= width;
    if (!roomBelow(y) && y - height >= MARGIN) y -= height;
  }
  const maxX = window.innerWidth - width - MARGIN;
  const maxY = window.innerHeight - height - MARGIN;
  return { x: Math.max(MARGIN, Math.min(x, maxX)), y: Math.max(MARGIN, Math.min(y, maxY)) };
}

/** Moves focus between the controls of the surface the key was pressed in. */
function handleArrowKeys(event: ReactKeyboardEvent<HTMLElement>): void {
  const surface = event.currentTarget;
  const controls = ownControls(surface);
  if (controls.length === 0) return;
  const index = controls.indexOf(document.activeElement as HTMLElement);
  let next: number | null = null;
  if (event.key === 'ArrowDown') next = index < 0 ? 0 : (index + 1) % controls.length;
  else if (event.key === 'ArrowUp') next = index < 0 ? controls.length - 1 : (index - 1 + controls.length) % controls.length;
  else if (event.key === 'Home') next = 0;
  else if (event.key === 'End') next = controls.length - 1;
  if (next === null) return;
  event.preventDefault();
  event.stopPropagation();
  controls[next].focus({ preventScroll: true });
}

interface RowContext {
  /** Runs an item's action and closes the menu unless the item keeps it open. */
  activate: (action: (() => void) | undefined, keepOpen?: boolean) => void;
  /** An open submenu tells the menu how to close it; the returned function takes that back. */
  registerSubmenu: (surface: HTMLElement, close: () => void) => () => void;
}

function MenuSurface({ items, ctx, className, label, style, surfaceRef, onKeyDown }: {
  items: MenuItem[];
  ctx: RowContext;
  className: string;
  label?: string;
  style: CSSProperties;
  surfaceRef?: RefObject<HTMLDivElement | null>;
  onKeyDown?: (event: ReactKeyboardEvent<HTMLDivElement>) => void;
}) {
  return (
    <div
      ref={surfaceRef}
      className={className}
      style={style}
      role="menu"
      aria-label={label}
      onKeyDown={event => {
        handleArrowKeys(event);
        onKeyDown?.(event);
      }}
    >
      {items.map(item => <MenuRow key={item.key} item={item} ctx={ctx} />)}
    </div>
  );
}

function MenuRow({ item, ctx }: { item: MenuItem; ctx: RowContext }) {
  if (item.kind === 'separator') return <div className="bio-context-sep" role="separator" />;
  if (item.kind === 'label') return <div className="bio-context-label" role="presentation">{item.label}</div>;
  if (item.kind === 'custom') return <div className="bio-context-custom" role="none">{item.render?.()}</div>;
  if (item.commandId) return <CommandMenuRow item={item} ctx={ctx} />;
  return <ItemRow item={item} ctx={ctx} />;
}

function CommandMenuRow({ item, ctx }: { item: MenuItem; ctx: RowContext }) {
  const command = useCommand(item.commandId!);
  if (!command.visible) return null;
  return (
    <ItemRow
      ctx={ctx}
      item={{
        ...item,
        label: item.label ?? command.title,
        hint: item.hint ?? command.shortcut,
        keyShortcuts: item.keyShortcuts ?? command.ariaKeyShortcuts,
        checked: item.kind === 'checkbox' || item.kind === 'radio' ? item.checked ?? command.checked : item.checked,
        disabled: item.disabled || !command.enabled,
        onClick: item.onClick ?? (() => { void command.run(item.args); }),
      }}
    />
  );
}

function ItemRow({ item, ctx }: { item: MenuItem; ctx: RowContext }) {
  const rowRef = useRef<HTMLButtonElement>(null);
  const submenuRef = useRef<HTMLDivElement>(null);
  const [submenu, setSubmenu] = useState<{ x: number; y: number } | null>(null);
  const hasChildren = Boolean(item.children?.length);
  const kind = item.kind ?? 'action';
  const role = kind === 'checkbox' ? 'menuitemcheckbox' : kind === 'radio' ? 'menuitemradio' : 'menuitem';

  const openSubmenu = (focus: boolean) => {
    if (!hasChildren || item.disabled) return;
    const rect = rowRef.current?.getBoundingClientRect();
    if (rect) {
      // Prefer opening to the right; flip left if it would overflow. A first
      // guess: the layout effect below places it by its measured size.
      const x = rect.right + SUBMENU_WIDTH > window.innerWidth ? rect.left - SUBMENU_WIDTH : rect.right;
      setSubmenu({ x, y: rect.top });
    }
    if (focus) window.requestAnimationFrame(() => focusControl(submenuRef.current, 'first'));
  };
  const closeSubmenu = (refocus: boolean) => {
    setSubmenu(null);
    if (refocus) rowRef.current?.focus({ preventScroll: true });
  };
  // Once it is rendered the submenu is as wide and as tall as its rows make
  // it: keep all of it inside the window, beside its row where that fits.
  useLayoutEffect(() => {
    const surface = submenuRef.current;
    const row = rowRef.current?.getBoundingClientRect();
    if (!submenu || !surface || !row) return;
    // Its laid-out size: the opening animation scales what is drawn.
    const width = surface.offsetWidth;
    const height = surface.offsetHeight;
    const fitsRight = row.right + width <= window.innerWidth - MARGIN;
    const side = fitsRight || row.left - width < MARGIN ? row.right : row.left - width;
    const x = Math.max(MARGIN, Math.min(side, window.innerWidth - width - MARGIN));
    const y = Math.max(MARGIN, Math.min(row.top, window.innerHeight - height - MARGIN));
    if (x !== submenu.x || y !== submenu.y) setSubmenu({ x, y });
  }, [submenu]);
  const submenuOpen = submenu !== null;
  const { registerSubmenu } = ctx;
  useLayoutEffect(() => {
    const surface = submenuRef.current;
    if (!submenuOpen || !surface) return;
    return registerSubmenu(surface, () => {
      setSubmenu(null);
      rowRef.current?.focus({ preventScroll: true });
    });
  }, [submenuOpen, registerSubmenu]);

  const onRowKeyDown = (event: ReactKeyboardEvent<HTMLButtonElement>) => {
    if (hasChildren && (event.key === 'ArrowRight' || event.key === 'Enter' || event.key === ' ')) {
      event.preventDefault();
      openSubmenu(true);
    }
  };

  return (
    <div
      className="bio-context-row"
      onMouseEnter={() => openSubmenu(false)}
      onMouseLeave={() => setSubmenu(null)}
    >
      <button
        ref={rowRef}
        type="button"
        role={role}
        aria-checked={kind === 'checkbox' || kind === 'radio' ? Boolean(item.checked) : undefined}
        className={`bio-context-item ${item.danger ? 'danger' : ''} ${hasChildren ? 'has-children' : ''}`}
        disabled={item.disabled}
        aria-haspopup={hasChildren ? 'menu' : undefined}
        aria-expanded={hasChildren ? submenu !== null : undefined}
        aria-keyshortcuts={item.keyShortcuts}
        onKeyDown={onRowKeyDown}
        onClick={() => {
          if (hasChildren) { openSubmenu(false); return; }
          ctx.activate(item.onClick, item.keepOpen);
        }}
      >
        {/* A checkbox or radio row shows its mark where other rows show an icon, on or off, so
            the row reads as a toggle and the shortcuts of a menu stay in one column. */}
        <span className="bio-context-item-icon" aria-hidden>
          {kind === 'checkbox' || kind === 'radio'
            ? <span className="bio-context-item-mark" data-kind={kind} data-checked={item.checked ? 'true' : 'false'} />
            : item.icon ? <Icon name={item.icon} size={15} /> : null}
        </span>
        <span className="bio-context-item-label">{item.label}</span>
        {item.hint && <span className="bio-context-item-hint" aria-hidden>{item.hint}</span>}
        {kind === 'action' && item.checked && <span className="bio-context-item-check" aria-hidden>✓</span>}
        {hasChildren && <span className="bio-context-item-arrow" aria-hidden><Icon name="chevronRight" size={13} /></span>}
      </button>
      {hasChildren && submenu && (
        <MenuSurface
          items={item.children!}
          ctx={ctx}
          surfaceRef={submenuRef}
          className="bio-context-menu bio-context-submenu"
          label={item.label}
          style={{ left: submenu.x, top: submenu.y }}
          onKeyDown={event => {
            if (event.key === 'ArrowLeft') {
              event.preventDefault();
              event.stopPropagation();
              closeSubmenu(true);
            }
          }}
        />
      )}
    </div>
  );
}

export function Menu({
  items,
  onClose,
  at,
  anchorRef,
  align = 'start',
  initialFocus = 'first',
  label,
  className,
}: MenuProps) {
  const surfaceRef = useRef<HTMLDivElement>(null);
  const [position, setPosition] = useState<{ x: number; y: number } | null>(null);
  // Where focus goes back to: the trigger, or what had focus when a context
  // menu opened.
  const returnFocusRef = useRef<HTMLElement | null>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  const submenusRef = useRef(new Map<HTMLElement, () => void>());
  const registerSubmenu = useCallback((surface: HTMLElement, close: () => void) => {
    submenusRef.current.set(surface, close);
    return () => { submenusRef.current.delete(surface); };
  }, []);

  // Before the position: the first render sits at the window's corner until
  // it is measured, which happens before the browser paints it.
  useLayoutEffect(() => {
    const focused = document.activeElement;
    returnFocusRef.current = anchorRef?.current ?? (focused instanceof HTMLElement ? focused : null);
    if (initialFocus !== 'none') focusControl(surfaceRef.current, initialFocus);
    // Only on open: the first focus is where the menu starts, not where it returns to.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const x = at?.x;
  const y = at?.y;
  useLayoutEffect(() => {
    const surface = surfaceRef.current;
    if (!surface) return;
    setPosition(placeMenu(surface, x === undefined || y === undefined ? undefined : { x, y }, anchorRef?.current ?? null, align));
  }, [x, y, anchorRef, align, items.length]);

  /** Gives focus back when it is still in the menu (an item's action may have moved it on). */
  const restoreFocus = useCallback(() => {
    const surface = surfaceRef.current;
    const target = returnFocusRef.current;
    if (surface && target?.isConnected && surface.contains(document.activeElement)) target.focus({ preventScroll: true });
  }, []);

  useEffect(() => {
    const isOutside = (target: EventTarget | null) => {
      if (!(target instanceof Node)) return true;
      if (surfaceRef.current?.contains(target)) return false;
      return !anchorRef?.current?.contains(target);
    };
    const onPointerDown = (event: MouseEvent) => {
      if (isOutside(event.target)) onCloseRef.current();
    };
    // An open menu is the top layer: it claims Escape in the capture phase,
    // before a dialog it was opened from can take the same press. Escape in a
    // submenu closes that submenu only.
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' && event.key !== 'Tab') return;
      event.preventDefault();
      if (event.key === 'Escape') {
        event.stopPropagation();
        const within = document.activeElement?.closest<HTMLElement>('[role="menu"]');
        const closeSubmenu = within ? submenusRef.current.get(within) : undefined;
        if (closeSubmenu) {
          closeSubmenu();
          return;
        }
      }
      restoreFocus();
      onCloseRef.current();
    };
    const onWheel = (event: WheelEvent) => {
      if (isOutside(event.target)) onCloseRef.current();
    };
    window.addEventListener('mousedown', onPointerDown, true);
    window.addEventListener('keydown', onKeyDown, true);
    window.addEventListener('wheel', onWheel, { passive: true });
    return () => {
      window.removeEventListener('mousedown', onPointerDown, true);
      window.removeEventListener('keydown', onKeyDown, true);
      window.removeEventListener('wheel', onWheel);
    };
  }, [anchorRef, restoreFocus]);

  const ctx: RowContext = {
    activate: (action, keepOpen) => {
      // Focus goes back before the action runs: a dialog the action opens
      // then notes the trigger as where to return to, and takes focus itself.
      if (!keepOpen) restoreFocus();
      action?.();
      if (!keepOpen) onClose();
    },
    registerSubmenu,
  };

  if (typeof document === 'undefined') return null;
  return createPortal(
    <MenuSurface
      items={items}
      ctx={ctx}
      surfaceRef={surfaceRef}
      className={`bio-context-menu${className ? ` ${className}` : ''}`}
      label={label}
      style={{ left: position?.x ?? 0, top: position?.y ?? 0 }}
    />,
    document.body,
  );
}

export default Menu;
