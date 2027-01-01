// Lists that stand by the day their entries are from: Versions and the audit log.

import type { TFunction } from 'i18next';
import '../../i18n/locales/en-surfaces/versions';

/** The entries by the day they are from, in the order of the list. */
export function byDay<T>(entries: readonly T[], timeOf: (entry: T) => string): Array<{ day: Date; entries: T[] }> {
  const days: Array<{ day: Date; entries: T[] }> = [];
  for (const entry of entries) {
    const day = new Date(timeOf(entry));
    const last = days[days.length - 1];
    if (last?.day.toDateString() === day.toDateString()) last.entries.push(entry);
    else days.push({ day, entries: [entry] });
  }
  return days;
}

/** Today, yesterday, or the date, with the year when it is not this one. */
export function dayName(day: Date, language: string, t: TFunction): string {
  const today = new Date();
  const yesterday = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 1);
  if (day.toDateString() === today.toDateString()) return t('versions.today');
  if (day.toDateString() === yesterday.toDateString()) return t('versions.yesterday');
  return new Intl.DateTimeFormat(language, day.getFullYear() === today.getFullYear()
    ? { weekday: 'long', day: 'numeric', month: 'long' } : { dateStyle: 'long' }).format(day);
}
