import type { CSSProperties, JSX } from 'react';

export interface SkeletonProps {
  variant?: 'text' | 'rect' | 'circle';
  width?: number | string;
  height?: number | string;
  className?: string;
  style?: CSSProperties;
}

export function Skeleton({ variant = 'rect', width, height, className, style }: SkeletonProps): JSX.Element {
  const resolved: CSSProperties = {
    width: typeof width === 'number' ? `${width}px` : width,
    height: typeof height === 'number' ? `${height}px` : height,
    ...style,
  };
  return (
    <span
      className={`bn-ui-skeleton ${className ?? ''}`.trim()}
      data-variant={variant}
      style={resolved}
      aria-hidden="true"
    />
  );
}

export interface SkeletonListProps {
  count?: number;
  rowHeight?: number;
  gap?: number;
  widths?: (number | string)[];
  className?: string;
}

export function SkeletonList({ count = 4, rowHeight = 14, gap = 8, widths, className }: SkeletonListProps): JSX.Element {
  return (
    <div className={`bn-ui-skeleton-stack ${className ?? ''}`.trim()} style={{ gap }}>
      {Array.from({ length: count }).map((_, i) => (
        <Skeleton key={i} variant="text" width={widths?.[i] ?? '100%'} height={rowHeight} />
      ))}
    </div>
  );
}
