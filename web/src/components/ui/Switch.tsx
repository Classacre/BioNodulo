export interface SwitchProps {
  checked: boolean;
  onChange: (checked: boolean) => void;
  /** Accessible name, when no visible label is referenced. */
  label?: string;
  /** Id of the element whose text names the switch. */
  labelledBy?: string;
  describedBy?: string;
  disabled?: boolean;
}

/**
 * An on/off control. A native button, so Tab reaches it and Space or Enter
 * flips it; role=switch with aria-checked tells assistive technology its state.
 */
export function Switch({ checked, onChange, label, labelledBy, describedBy, disabled }: SwitchProps) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      aria-labelledby={labelledBy}
      aria-describedby={describedBy}
      className={checked ? 'toggle on' : 'toggle'}
      disabled={disabled}
      onClick={() => onChange(!checked)}
    />
  );
}
