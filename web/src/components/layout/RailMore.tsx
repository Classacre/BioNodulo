import '../../styles/ux/shell.css';
import { useRef, useState } from 'react';
import { useAtom } from 'jotai';
import { useTranslation } from 'react-i18next';
import type { PanelDescriptor } from '../../features/panels/panelRegistry';
import { railPinnedAtom } from '../../state/layoutAtoms';
import Icon from '../ui/Icon';
import { Menu, type MenuItem } from '../ui/Menu';

/**
 * The rail's More button: the panels that have no button of their own, one
 * step away. A row opens its panel; the rows under the separator choose which
 * of them keep a button in the rail.
 */
export default function RailMore({ panels }: { panels: readonly PanelDescriptor[] }) {
  const { t } = useTranslation();
  const [pinned, setPinned] = useAtom(railPinnedAtom);
  const [open, setOpen] = useState(false);
  const anchor = useRef<HTMLButtonElement | null>(null);
  if (panels.length === 0) return null;

  const label = t('panels.morePanels');
  const togglePinned = (id: string) => {
    setPinned(current => (current.includes(id) ? current.filter(other => other !== id) : [...current, id]));
  };
  const items: MenuItem[] = [
    ...panels.map((panel): MenuItem => ({
      key: panel.id, commandId: panel.commandId, icon: panel.icon, label: t(panel.titleKey),
    })),
    { key: 'keep', kind: 'separator' },
    ...panels.map((panel): MenuItem => ({
      key: `keep-${panel.id}`,
      kind: 'checkbox',
      label: t('panels.keepInRail', { name: t(panel.titleKey) }),
      checked: pinned.includes(panel.id),
      keepOpen: true,
      onClick: () => togglePinned(panel.id),
    })),
  ];
  return (
    <>
      <button
        ref={anchor}
        className={`rail-btn ${open ? 'active' : ''}`}
        onClick={() => setOpen(current => !current)}
        aria-label={label}
        aria-haspopup="menu"
        aria-expanded={open}
        data-rail-more
        type="button"
      >
        <Icon name="more" size={18} />
      </button>
      {open && <Menu items={items} anchorRef={anchor} label={label} onClose={() => setOpen(false)} />}
    </>
  );
}
