// What the solver refused for this Mac, in words: the tools question before a
// run and the message of an installation that ended this way say the same.
// Loaded with them, on first use.

import i18n from '../../i18n';
import '../../i18n/locales/en-surfaces/issues';

type Refused = readonly (readonly string[])[];

const missingTools = (refused: Refused) => refused.filter(group => group.length === 1).flat();

/** One sentence for the tools that do not exist for this Mac, and one for each group that cannot be installed together. */
export function refusedToolsText(refused: Refused): string {
  const missing = missingTools(refused);
  return [
    ...(missing.length > 0 ? [i18n.t('issues.refused.missing', { tools: missing.join(', ') })] : []),
    ...refused.filter(group => group.length > 1).map(group => i18n.t('issues.refused.together', { tools: group.join(', ') })),
  ].join(' ');
}

/** The same, and what the person can do. */
export function refusedToolsAdvice(refused: Refused): string {
  const advice = missingTools(refused).length > 0 ? i18n.t('issues.refused.without') : i18n.t('issues.refused.separate');
  return `${refusedToolsText(refused)} ${advice}`;
}
