import type { CSSProperties, ReactElement } from 'react';
import i18n from '../../i18n';

const SIZES = { sm: 12, md: 16, lg: 22, xl: 32 } as const;
const STROKES = { sm: 2, md: 2, lg: 2.5, xl: 3 } as const;

export interface SpinnerProps {
  size?: keyof typeof SIZES | number;
  /** Override the inherited colour (rare). */
  color?: string;
  className?: string;
  style?: CSSProperties;
  /** Accessible label; defaults to the active locale's generic loading label. */
  label?: string;
}

export function Spinner({ size = 'md', color, className, style, label }: SpinnerProps): ReactElement {
  const dimension = typeof size === 'number' ? size : SIZES[size];
  const stroke = typeof size === 'number' ? Math.max(1.5, dimension / 8) : STROKES[size];
  return (
    <span
      role="status"
      aria-live="polite"
      aria-label={label ?? i18n.t('common.loading')}
      className={`bn-ui-spinner ${className ?? ''}`.trim()}
      style={{
        width: dimension,
        height: dimension,
        borderWidth: stroke,
        color: color ?? 'currentColor',
        ...style,
      }}
    />
  );
}
