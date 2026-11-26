import type { TFunction } from 'i18next';

const UNITS = ['common.sizeBytes', 'common.sizeKB', 'common.sizeMB', 'common.sizeGB'] as const;

/**
 * A size in bytes as a person reads it, in the language's number format:
 * whole bytes, then KB, MB or GB (of 1024) with one decimal below 100 and
 * none from there on ("512 B", "2.0 KB", "45.3 MB", "512 MB").
 */
export function formatBytes(bytes: number, t: TFunction, language: string): string {
  let unit = 0;
  let size = Math.max(0, bytes);
  while (size >= 1024 && unit < UNITS.length - 1) {
    size /= 1024;
    unit += 1;
  }
  const decimals = unit > 0 && size < 100 ? 1 : 0;
  const number = new Intl.NumberFormat(language, { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
  return t(UNITS[unit], { size: number.format(size) });
}
