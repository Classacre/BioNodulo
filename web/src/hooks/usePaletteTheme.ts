import { useCallback, useEffect, useMemo } from 'react';
import { useSyncExternalStore } from 'react';
import {
  applyPalette,
  getActivePaletteId,
  getBuiltInPalettes,
  getPaletteRevision,
  setActivePaletteId,
  subscribePalettes,
  systemDefaultPaletteId,
} from '../state/palettes';

export function usePaletteTheme() {
  const paletteId = useSyncExternalStore(
    subscribePalettes,
    getActivePaletteId,
    getActivePaletteId,
  );
  const paletteRevision = useSyncExternalStore(
    subscribePalettes,
    getPaletteRevision,
    getPaletteRevision,
  );
  const palettes = useMemo(() => getBuiltInPalettes(), [paletteRevision]);

  // A palette is fully self-describing: applying it sets the CSS variables AND
  // the light/dark class from the palette's own mode. Nothing else manages the
  // theme, so a single apply on change is enough — no class observer needed.
  useEffect(() => {
    applyPalette(paletteId);
  }, [paletteId]);

  const setPalette = useCallback((id: string) => {
    setActivePaletteId(id);
    applyPalette(id);
  }, []);

  const resetPalette = useCallback(() => {
    const id = systemDefaultPaletteId();
    setActivePaletteId(id);
    applyPalette(id);
  }, []);

  return {
    paletteId,
    palettes,
    setPalette,
    resetPalette,
  };
}
