// A menu opened at the pointer: the canvas (nodes, edges, pane), workspace
// files. Items are plain data (see Menu); one level of submenu through
// `children`.
import { Menu, type MenuItem } from './Menu';

export type { MenuItem };

interface ContextMenuProps {
  x: number;
  y: number;
  items: MenuItem[];
  onClose: () => void;
}

export default function ContextMenu({ x, y, items, onClose }: ContextMenuProps) {
  return <Menu at={{ x, y }} items={items} onClose={onClose} />;
}
