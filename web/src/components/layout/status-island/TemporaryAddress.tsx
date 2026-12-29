import { useEffect, useState } from 'react';
import { getDesktopInfo, isDesktop } from '../../../desktop/host';

export interface AwayAddress {
  port: number;
  homePort: number;
}

/**
 * In the desktop app, the editor's port when the app started it away from
 * its usual one (that port was taken). The browser keeps a page's data per
 * address, so the person's usual workflows are not here.
 */
export function useTemporaryAddress(): AwayAddress | null {
  const [away, setAway] = useState<AwayAddress | null>(null);
  useEffect(() => {
    if (!isDesktop()) return;
    let live = true;
    getDesktopInfo()
      .then(({ address }) => {
        if (live && address && address.port !== address.home_port) setAway({ port: address.port, homePort: address.home_port });
      })
      .catch(() => undefined);
    return () => { live = false; };
  }, []);
  return away;
}
