import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { HELP_MENU_IDS } from '../../commands/definitions/help';
import { useCommands } from '../../commands/registry';
import Icon from '../ui/Icon';
import { Menu, type MenuItem } from '../ui/Menu';

/**
 * The rail's Help button: a menu of the Help commands, each with the icon of
 * its definition. The pages that open in the browser carry the external-link
 * icon, so nothing leaves the editor without saying so first.
 */
export default function HelpMenu() {
  const { t } = useTranslation();
  const commands = useCommands();
  const [open, setOpen] = useState(false);
  const anchor = useRef<HTMLButtonElement | null>(null);
  const label = t('helpMenu.label');
  const items: MenuItem[] = HELP_MENU_IDS.map(id => ({
    key: id,
    commandId: id,
    icon: commands.find(command => command.id === id)?.icon,
  }));
  return (
    <>
      <button
        ref={anchor}
        className={`rail-btn ${open ? 'active' : ''}`}
        onClick={() => setOpen(current => !current)}
        title={label}
        aria-label={label}
        aria-haspopup="menu"
        aria-expanded={open}
        type="button"
      >
        <Icon name="help" size={18} />
      </button>
      {open && <Menu items={items} anchorRef={anchor} label={label} onClose={() => setOpen(false)} />}
    </>
  );
}
