import type { KeyboardEvent as ReactKeyboardEvent } from 'react';
import { useDeferredValue, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react';
import type { TFunction } from 'i18next';
import { useTranslation } from 'react-i18next';
import '../../i18n';
import '../../i18n/locales/en-surfaces/commandPalette';
import Icon from './Icon';
import { Dialog } from './Dialog';
import { useCommandContext, type CommandContext } from '../../commands/context';
import { useFuzzyMatcher, useKeptEnter } from '../../features/nodeSearch/fuzzyMatcher';
import { MATCH_STAGE, nameMatchStage } from '../../features/nodeSearch/searchNodes';
import {
  runPaletteRow,
  searchPaletteProvider,
  usePaletteProviders,
  type PaletteProvider,
} from '../../commands/paletteProviders';
import {
  commandDescription,
  commandTitle,
  executeCommand,
  isCommandChecked,
  isCommandEnabled,
  isCommandVisible,
  useCommands,
  type Command,
} from '../../commands/registry';
import {
  COMMAND_GROUP_LABELS,
  COMMAND_GROUP_ORDER,
  closeCommandPalette,
  useCommandPaletteScope,
} from '../../state/commandPalette';
import {
  formatKeybinding,
  getKeybindingsSnapshot,
  keybindingParts,
  subscribeKeybindings,
  type KeybindingRecord,
} from '../../state/keybindings';
import type { TypedAhead } from './PendingSearch';

interface PaletteItem {
  key: string;
  label: string;
  description?: string;
  icon: string;
  /** The first binding in effect, in its stored form. */
  binding?: string;
  disabled: boolean;
  run(): void;
}

interface CommandRow {
  /** Translation key of the group heading; also what identifies the group. */
  groupKey: string;
  /** Everything the query is matched against, lower-cased. */
  search: string;
  keywords: readonly string[];
  item: PaletteItem;
}

interface PaletteGroup {
  key: string;
  label: string;
  items: PaletteItem[];
  /** Holds provider rows that carry a match stage (node search results). */
  staged: boolean;
}

const GROUP_KEY_ORDER = COMMAND_GROUP_ORDER.map(group => COMMAND_GROUP_LABELS[group]);

function groupRank(groupKey: string): number {
  const index = GROUP_KEY_ORDER.indexOf(groupKey);
  return index === -1 ? GROUP_KEY_ORDER.length : index;
}

function buildCommandRows(
  commands: readonly Command[], ctx: CommandContext | null, bindings: KeybindingRecord[], t: TFunction,
): CommandRow[] {
  const bindingById = new Map(bindings.map(record => [record.id, record.binding]));
  const rows: CommandRow[] = [];
  for (const command of commands) {
    if (command.palette === false || !isCommandVisible(command, ctx)) continue;
    const label = commandTitle(command, t);
    const description = commandDescription(command, t, ctx);
    const groupKey = COMMAND_GROUP_LABELS[command.group];
    rows.push({
      groupKey,
      search: [label, description, command.group, t(groupKey), ...(command.keywords ?? [])]
        .filter(Boolean).join(' ').toLowerCase(),
      keywords: command.keywords ?? [],
      item: {
        key: command.id,
        label,
        description,
        icon: command.icon ?? (isCommandChecked(command, ctx) ? 'check' : 'chevronRight'),
        binding: bindingById.get(command.id) || undefined,
        disabled: !isCommandEnabled(command, ctx),
        run: () => { void executeCommand(command.id); },
      },
    });
  }
  return rows;
}

function buildGroups(
  rows: CommandRow[], providers: readonly PaletteProvider[], query: string, ctx: CommandContext | null, t: TFunction,
): PaletteGroup[] {
  const needle = query.toLowerCase();
  const groups = new Map<string, PaletteGroup>();
  const add = (groupKey: string, item: PaletteItem, staged = false) => {
    let group = groups.get(groupKey);
    if (!group) {
      group = { key: groupKey, label: t(groupKey), items: [], staged: false };
      groups.set(groupKey, group);
    }
    group.items.push(item);
    group.staged ||= staged;
  };

  // Best match stage of a command title (keywords count as its aliases) and of
  // a staged provider row; a command found only through its description or
  // group name counts as a description match.
  let bestCommand: number = Infinity;
  let bestProvided: number = Infinity;
  for (const row of rows) {
    if (needle && !row.search.includes(needle)) continue;
    add(row.groupKey, row.item);
    if (needle) {
      bestCommand = Math.min(bestCommand, nameMatchStage(row.item.label, needle, row.keywords) ?? MATCH_STAGE.details);
    }
  }
  if (ctx) {
    for (const provider of providers) {
      for (const row of searchPaletteProvider(provider, query, ctx, t)) {
        const staged = row.stage !== undefined;
        if (staged) bestProvided = Math.min(bestProvided, row.stage!);
        add(provider.groupKey, {
          key: `${provider.id}:${row.id}`,
          label: row.label,
          description: row.description,
          icon: 'chevronRight',
          disabled: false,
          run: () => { void runPaletteRow(provider, row); },
        }, staged);
      }
    }
  }
  // Command groups in their fixed order, then groups only providers fill, in
  // the order the providers registered (the sort is stable). The node groups
  // come first only when the query is a node's name ("string"), or when it
  // names no command by its title or keywords: a command title with a word
  // the query starts ("minimap" in Minimap) keeps its command first, so
  // Enter runs it, even when a node's name starts with the query (Minimap2
  // Align).
  const stagedFirst = bestProvided < bestCommand
    && (bestProvided === MATCH_STAGE.exact || bestCommand > MATCH_STAGE.aliasWord);
  return Array.from(groups.values()).sort((a, b) => (
    (stagedFirst ? Number(b.staged) - Number(a.staged) : 0) || groupRank(a.key) - groupRank(b.key)
  ));
}

/**
 * The row Enter acts on: `index` when it can act, else the nearest row below
 * it that can, else the nearest above; -1 when no row can. A greyed-out row
 * is never the highlighted choice.
 */
function actionableIndex(items: readonly { disabled: boolean }[], index: number): number {
  if (items.length === 0) return -1;
  const start = Math.min(Math.max(index, 0), items.length - 1);
  for (let at = start; at < items.length; at += 1) if (!items[at].disabled) return at;
  for (let at = start - 1; at >= 0; at -= 1) if (!items[at].disabled) return at;
  return -1;
}

function Shortcut({ binding }: { binding: string }) {
  return (
    <span className="bn-ui-kbd-list" aria-label={formatKeybinding(binding)}>
      {keybindingParts(binding).map(part => <kbd key={part}>{part}</kbd>)}
    </span>
  );
}

/** The open palette. It starts from what was typed while its code was on its way (`typed`). */
export function CommandPaletteBody({ typed }: { typed: TypedAhead }) {
  const { t } = useTranslation();
  const commands = useCommands();
  const ctx = useCommandContext();
  const bindings = useSyncExternalStore(subscribeKeybindings, getKeybindingsSnapshot, getKeybindingsSnapshot);
  const allProviders = usePaletteProviders();
  // Opened for one provider (Insert snippet): only its rows, no commands.
  const scope = useCommandPaletteScope();
  const scoped = scope ? allProviders.find(provider => provider.id === scope) : undefined;
  const providers = useMemo(() => (scoped ? [scoped] : allProviders), [scoped, allProviders]);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const listRef = useRef<HTMLDivElement | null>(null);
  const [query, setQuery] = useState(typed.text);
  const deferredQuery = useDeferredValue(query.trim());
  const [activeIndex, setActiveIndex] = useState(0);

  // Titles and search text depend on the commands and the language, not on the
  // query, so typing only filters.
  const commandRows = useMemo(
    () => (scoped ? [] : buildCommandRows(commands, ctx, bindings, t)),
    [scoped, commands, ctx, bindings, t],
  );
  const matcher = useFuzzyMatcher();
  const groups = useMemo(
    () => buildGroups(commandRows, providers, deferredQuery, ctx, t),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- searched again once the typo matcher has arrived
    [commandRows, providers, deferredQuery, ctx, t, matcher],
  );
  const visibleItems = useMemo(() => groups.flatMap(group => group.items), [groups]);
  const active = actionableIndex(visibleItems, activeIndex);

  // The palette's rows move down when typo matches arrive; a highlight the
  // person moved in this list goes with its row.
  const movedIn = useRef<string | null>(null);
  const highlighted = useRef<string | undefined>(undefined);
  useLayoutEffect(() => {
    if (movedIn.current !== deferredQuery) return;
    const at = visibleItems.findIndex(item => item.key === highlighted.current);
    if (at >= 0) setActiveIndex(at);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only when the typo matcher arrives
  }, [matcher]);
  useLayoutEffect(() => { highlighted.current = visibleItems[active]?.key; });
  const highlight = (index: number) => {
    movedIn.current = deferredQuery;
    setActiveIndex(index);
  };

  useEffect(() => {
    setActiveIndex(index => Math.min(index, Math.max(0, visibleItems.length - 1)));
  }, [visibleItems.length]);

  useEffect(() => {
    const row = listRef.current?.querySelector<HTMLElement>('[data-active="true"]');
    row?.scrollIntoView({ block: 'nearest' });
  }, [active]);

  // Another query starts at its first row, also one typed before.
  const changeQuery = (value: string) => {
    if (value.trim() !== query.trim()) {
      movedIn.current = null;
      setActiveIndex(0);
    }
    setQuery(value);
  };

  /** The row `direction` of `from` that can act; the list wraps. */
  const rowBeside = (from: number, direction: 1 | -1) => {
    let next = from;
    for (let step = 0; step < visibleItems.length; step += 1) {
      next = (next + direction + visibleItems.length) % visibleItems.length;
      if (!visibleItems[next]?.disabled) break;
    }
    return next;
  };
  const moveActive = (direction: 1 | -1) => {
    if (visibleItems.length) highlight(rowBeside(active < 0 ? activeIndex : active, direction));
  };

  // Closed first, so an item may open the palette again (for one provider).
  const selectItem = (item: PaletteItem | undefined) => {
    if (!item || item.disabled) return;
    closeCommandPalette();
    item.run();
  };
  const keptEnter = useKeptEnter(matcher, query.trim(), deferredQuery, () => selectItem(visibleItems[actionableIndex(visibleItems, 0)]));

  // What was pressed while this part loaded, once and in its order.
  useEffect(() => {
    const { moves, enter } = typed;
    typed.moves = 0;
    typed.enter = false;
    let row = active;
    if (row >= 0) for (let left = Math.abs(moves); left > 0; left -= 1) row = rowBeside(row, moves > 0 ? 1 : -1);
    if (row !== active) {
      highlighted.current = visibleItems[row].key;
      highlight(row);
    }
    if (enter) {
      if (row < 0) keptEnter.keep();
      else selectItem(visibleItems[row]);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, on the first list
  }, []);

  const onKeyDown = (event: ReactKeyboardEvent) => {
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') keptEnter.drop();
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      moveActive(1);
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      moveActive(-1);
    } else if (event.key === 'Enter') {
      event.preventDefault();
      if (active < 0) keptEnter.keep();
      else selectItem(visibleItems[active]);
    }
  };

  let itemIndex = 0;

  return (
    <Dialog
      title={t('commandPalette.title')}
      placement="top"
      className={typed.drawn ? 'bn-ui-command is-carried-on' : 'bn-ui-command'}
      hideTitle
      initialFocus={inputRef}
      onClose={closeCommandPalette}
    >
      <div className="bn-ui-command-frame" onKeyDown={onKeyDown}>
        <div className="bn-ui-command-input-wrap">
          <Icon name="search" size={16} />
          <input
            aria-label={t('commandPalette.searchLabel')}
            className="bn-ui-command-input"
            onChange={event => changeQuery(event.target.value)}
            placeholder={t(scoped?.placeholderKey ?? 'commandPalette.placeholder')}
            ref={inputRef}
            value={query}
          />
          <kbd>{t('commandPalette.escapeKey')}</kbd>
        </div>
        {/* Said here too: the message everywhere else lies behind this dialog. */}
        {!scoped && matcher === 'failed' && deferredQuery && (
          <div
            className="bn-ui-command-notice"
            role="alert"
            // These keys press Reload; the frame would run the highlighted command with them.
            onKeyDown={event => { if (event.key === 'Enter' || event.key === ' ') event.stopPropagation(); }}
          >
            <strong>{t('errorBoundary.loadFailedTitle')}</strong>
            <span>{t('errorBoundary.loadFailedHint')}</span>
            <button type="button" className="btn btn-sm" onClick={() => window.location.reload()}>{t('errorBoundary.reload')}</button>
          </div>
        )}
        <div className="bn-ui-command-list" ref={listRef} role="listbox">
          {groups.length ? groups.map(group => (
            <div key={group.key}>
              <div className="bn-ui-command-group">{group.label}</div>
              {group.items.map(item => {
                const currentIndex = itemIndex;
                itemIndex += 1;
                return (
                  <button
                    aria-selected={active === currentIndex}
                    className="bn-ui-command-item"
                    data-active={active === currentIndex}
                    disabled={item.disabled}
                    key={item.key}
                    onClick={() => selectItem(item)}
                    // Not on entering: rows that move under a resting pointer take no highlight.
                    onMouseMove={() => { if (!item.disabled && active !== currentIndex) highlight(currentIndex); }}
                    role="option"
                    type="button"
                  >
                    <span aria-hidden="true"><Icon name={item.icon} size={15} /></span>
                    <span className="bn-ui-command-text" title={item.description}>
                      <span className="bn-ui-command-label">{item.label}</span>
                      {item.description ? <span className="bn-ui-command-description">{item.description}</span> : null}
                    </span>
                    {item.binding ? <Shortcut binding={item.binding} /> : null}
                  </button>
                );
              })}
            </div>
          )) : deferredQuery && matcher === 'loading' ? null : (
            <div className="bn-ui-empty">{t(scoped?.emptyKey ?? 'commandPalette.empty')}</div>
          )}
        </div>
      </div>
    </Dialog>
  );
}
