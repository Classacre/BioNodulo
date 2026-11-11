import type { ButtonHTMLAttributes, ReactNode } from 'react';
import { useCommand } from './useCommand';

interface CommandButtonProps extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'onClick' | 'title' | 'type'> {
  commandId: string;
  args?: unknown;
  /** Tooltip text; the command's title when omitted. The shortcut is appended either way. */
  label?: string;
  /** Button content; the command's title when omitted. */
  children?: ReactNode;
}

/**
 * A button that is one command: hidden when the command is, disabled when the
 * command is, and its tooltip names the binding currently in effect.
 */
export function CommandButton({ commandId, args, label, children, disabled, ...rest }: CommandButtonProps) {
  const command = useCommand(commandId);
  if (!command.visible) return null;
  const text = label ?? command.title;
  return (
    <button
      {...rest}
      type="button"
      disabled={disabled || !command.enabled}
      title={command.shortcut ? `${text} (${command.shortcut})` : text}
      onClick={() => { void command.run(args); }}
    >
      {children ?? command.title}
    </button>
  );
}
