import '../../styles/ux/shell.css';
import { useEffect, useRef, useState, useSyncExternalStore, type KeyboardEvent as ReactKeyboardEvent } from 'react';
import type { TFunction } from 'i18next';
import { useTranslation } from 'react-i18next';
import { APP_MENU, SEPARATOR, setAppMenuButton, visibleEntries, type AppMenuEntry } from '../../commands/appMenu';
import { useCommandContext, type CommandContext } from '../../commands/context';
import { executeCommand, isCommandEnabled, isCommandVisible, useCommands, type Command } from '../../commands/registry';
import { hasOpenOverlay } from '../../state/overlays';
import { getPaletteRevision, listPalettes, paletteDisplayName, subscribePalette } from '../../state/palettes';
import Icon from '../ui/Icon';
import { Menu, type MenuItem } from '../ui/Menu';

function BrandMark() {
  return (
    <svg className="mark" viewBox="0 0 64 64" aria-hidden="true">
      <rect width="64" height="64" rx="18" fill="#111314" />
      <circle cx="19" cy="22" r="7" fill="#7ee6b4" />
      <circle cx="45" cy="20" r="7" fill="#d7f36b" />
      <circle cx="32" cy="44" r="8" fill="#8fb7ff" />
      <path d="M25 22h13M23 28l6 10M41 27l-6 11" stroke="#f5f1e8" strokeWidth="4" strokeLinecap="round" />
    </svg>
  );
}

/**
 * A menu shows icons on every row or on none: rows with and without one side
 * by side read as a menu that was never finished. Checkbox and radio rows draw
 * their mark in the icon's place and take no part in the count.
 */
function withUniformIcons(items: MenuItem[]): MenuItem[] {
  const rows = items.filter(item => item.kind !== 'separator' && item.kind !== 'checkbox' && item.kind !== 'radio');
  const complete = rows.every(item => item.icon);
  return items.map(item => (!complete && item.icon ? { ...item, icon: undefined } : item));
}

function toMenuItems(
  entries: readonly AppMenuEntry[],
  commands: ReadonlyMap<string, Command>,
  t: TFunction,
  ctx: CommandContext | null,
): MenuItem[] {
  const items = entries.map((entry, index): MenuItem => {
    if (entry === SEPARATOR) return { key: `separator-${index}`, kind: 'separator' };
    if (typeof entry === 'string') {
      const command = commands.get(entry);
      // A command that reports a state is a toggle and shows its mark.
      return { key: entry, commandId: entry, icon: command?.icon, kind: command?.checked ? 'checkbox' : 'action' };
    }
    if ('items' in entry) {
      const children = toMenuItems(entry.items, commands, t, ctx);
      // A submenu none of whose commands can act now is greyed out, as they are.
      const allDisabled = ctx !== null && entry.items.every(item => {
        const command = typeof item === 'string' ? commands.get(item) : undefined;
        return item === SEPARATOR || (command !== undefined && !isCommandEnabled(command, ctx));
      });
      return { key: entry.id, label: t(entry.titleKey), children, disabled: allDisabled };
    }
    // Trying a palette keeps the menu open, so several can be compared.
    const palettes = listPalettes().filter(palette => commands.has(`palette.${palette.id}`));
    return {
      key: entry.id,
      label: t(entry.titleKey),
      children: palettes
        .filter((palette, at) => palettes.findIndex(other => other.id === palette.id) === at)
        .map(palette => ({
          key: palette.id,
          commandId: `palette.${palette.id}`,
          kind: 'radio',
          label: paletteDisplayName(palette, t),
          keepOpen: true,
        })),
    };
  });
  return withUniformIcons(items);
}

/**
 * Alt pressed and released with nothing in between, the way a desktop
 * application's menu bar is reached. No key binding can say "a modifier on its
 * own", so the press is recognised here and runs the same command as F10.
 */
function useAltTap(): void {
  useEffect(() => {
    let armed = false;
    const disarm = () => { armed = false; };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Alt') armed = false;
      else if (!event.repeat) armed = !event.ctrlKey && !event.metaKey && !event.shiftKey;
    };
    const onKeyUp = (event: KeyboardEvent) => {
      if (event.key !== 'Alt' || !armed) return;
      armed = false;
      if (hasOpenOverlay()) return;
      // The browser would move focus to its own menu.
      event.preventDefault();
      void executeCommand('view.focusMenu');
    };
    window.addEventListener('keydown', onKeyDown, true);
    window.addEventListener('keyup', onKeyUp, true);
    // Alt+drag, Alt+click and Alt+wheel are gestures of their own, and a
    // window switch with Alt+Tab never sends the key's release.
    window.addEventListener('pointerdown', disarm, true);
    window.addEventListener('wheel', disarm, { capture: true, passive: true });
    window.addEventListener('blur', disarm);
    return () => {
      window.removeEventListener('keydown', onKeyDown, true);
      window.removeEventListener('keyup', onKeyUp, true);
      window.removeEventListener('pointerdown', disarm, true);
      window.removeEventListener('wheel', disarm, true);
      window.removeEventListener('blur', disarm);
    };
  }, []);
}

/**
 * The logo is the application menu: File, Edit, View, Run and Help, each a
 * submenu of commands. A command that is not registered, or is hidden in this
 * editor, has no row, and a menu or a group left without rows is not shown.
 */
export default function AppMenu() {
  const { t } = useTranslation();
  const registered = useCommands();
  const ctx = useCommandContext();
  // The palette rows follow the palette list and show which one is active.
  useSyncExternalStore(subscribePalette, getPaletteRevision, getPaletteRevision);
  const [open, setOpen] = useState(false);
  const anchor = useRef<HTMLButtonElement | null>(null);
  useAltTap();
  useEffect(() => {
    setAppMenuButton(anchor.current);
    return () => setAppMenuButton(null);
  }, []);

  const commands = new Map(registered.map(command => [command.id, command]));
  const isVisible = (id: string) => {
    const command = commands.get(id);
    return command !== undefined && isCommandVisible(command, ctx);
  };
  const items: MenuItem[] = open
    ? APP_MENU.flatMap(section => {
      const entries = visibleEntries(section.items, isVisible);
      return entries.length > 0
        ? [{ key: section.id, label: t(section.titleKey), children: toMenuItems(entries, commands, t, ctx) }]
        : [];
    })
    : [];

  const label = t('appMenu.label');
  const onKeyDown = (event: ReactKeyboardEvent<HTMLButtonElement>) => {
    if (event.key !== 'ArrowDown' || open) return;
    event.preventDefault();
    setOpen(true);
  };
  return (
    <>
      <button
        ref={anchor}
        type="button"
        className="app-menu-button"
        onClick={() => setOpen(current => !current)}
        onKeyDown={onKeyDown}
        title={label}
        aria-label={label}
        aria-haspopup="menu"
        aria-expanded={open}
      >
        <BrandMark />
        <strong>BioNodulo</strong>
        <Icon name="chevronDown" size={12} />
      </button>
      {open && <Menu items={items} anchorRef={anchor} label={label} className="app-menu" onClose={() => setOpen(false)} />}
    </>
  );
}
