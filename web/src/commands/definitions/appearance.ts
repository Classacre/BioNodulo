import { COMMAND_GROUPS } from '../../state/commandPalette';
import {
  applyPalette,
  getActivePaletteId,
  listPalettes,
  paletteDisplayName,
  setActivePaletteId,
  subscribePalettes,
  type ThemePalette,
} from '../../state/palettes';
import { registerCommands, type Command } from '../registry';

function paletteCommands(palettes: ThemePalette[]): Command[] {
  const commands: Command[] = [];
  const seen = new Set<string>();
  for (const palette of palettes) {
    // Built-in palettes come first and win an id clash, as they do when a
    // palette is looked up by id.
    if (seen.has(palette.id)) continue;
    seen.add(palette.id);
    commands.push({
      id: `palette.${palette.id}`,
      titleKey: 'commandPalette.commands.palette.use',
      titleValues: t => ({ name: paletteDisplayName(palette, t) }),
      description: (_ctx, t) => (
        palette.descriptionKey ? t(palette.descriptionKey, { defaultValue: palette.description }) : palette.description
      ),
      group: COMMAND_GROUPS.Appearance,
      // People look for a palette as a theme ("dark theme").
      keywords: ['theme'],
      checked: () => getActivePaletteId() === palette.id,
      run: () => {
        setActivePaletteId(palette.id);
        applyPalette(palette.id);
      },
    });
  }
  return commands;
}

/**
 * One "use this palette" command per theme palette. Custom palettes are added,
 * edited and removed at run time, so the commands follow the palette store.
 */
export function registerAppearanceCommands(): () => void {
  let palettes = listPalettes();
  let dispose = registerCommands(paletteCommands(palettes));
  const unsubscribe = subscribePalettes(() => {
    const next = listPalettes();
    // The store also notifies when the active palette changes; the commands
    // only depend on which palettes exist.
    if (next.length === palettes.length && next.every((palette, index) => palette === palettes[index])) return;
    dispose();
    palettes = next;
    dispose = registerCommands(paletteCommands(next));
  });
  return () => {
    unsubscribe();
    dispose();
  };
}
