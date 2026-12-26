// The message about settings that a workflow gave two values, one of them in a
// field its step no longer has. Loaded when there are any (olderInputs.ts).
import i18n from '../../i18n';
import '../../i18n/locales/en-surfaces/olderInputs';
import { toast } from '../../state/notifications';
import type { ObjectInfo } from '../../types';
import { choiceText } from '../../utils/nodeLayout';
import { paramLabel } from '../../utils/paramLabels';
import { REDACTED } from '../../utils/redaction';
import { nodeTitleOf } from '../issues/graphChecks';
import { specOf, type TwoValues } from './olderInputs';

/** One message per workflow; it stays until the person closes it. */
export function tellOfTwoValues(id: string, name: string, told: readonly TwoValues[], objectInfo: ObjectInfo): void {
  const settings = told.map(({ node, input, counts, other }) => {
    const meta = objectInfo[node.type];
    const spec = specOf(meta, input);
    const text = (value: unknown) => (value === undefined ? i18n.t('olderInputs.link') : spec?.password ? REDACTED : choiceText(spec, value));
    return i18n.t('olderInputs.setting', {
      step: nodeTitleOf(node, meta), input: paramLabel(input, spec), value: text(counts), other: text(other),
    });
  });
  toast.warning(i18n.t('olderInputs.title', { count: told.length, name: name || i18n.t('common.untitled') }), {
    id: `older-inputs:${id}`,
    message: i18n.t('olderInputs.message', { count: told.length, settings: settings.join('; ') }),
    duration: null,
  });
}
