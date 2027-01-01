// The names of what a cloud run left on a step, as a run on this computer names
// its outputs there: the first three with their size, also those nobody can
// show, then "+2 more", which opens the list of the eye.
import { useTranslation } from 'react-i18next';
import { VISIBLE_OUTPUTS } from '../../features/runFeedback/NodeRunResult';
import { labelsOf, type StepResult } from '../../features/runFeedback/stepResults';
import { formatBytes } from '../../utils/formatBytes';
import { ResultListButton } from './NodeResultMenu';
import '../../i18n/locales/en-surfaces/canvas';
import '../../i18n/locales/en-surfaces/runFeedback';

export default function CloudFiles({ results }: { results: StepResult[] }) {
  const { t, i18n } = useTranslation();
  const labels = labelsOf(results);
  const hidden = results.length - VISIBLE_OUTPUTS;
  return (
    <div className="node-run-result nodrag">
      {results.slice(0, VISIBLE_OUTPUTS).map(({ key, size, open }, index) => (
        <div key={key} className="node-run-output is-path">
          <button
            type="button" className="node-run-output-chip nodrag" title={t('canvas.previewOpen', { name: labels[index] })}
            onClick={event => { if (event.detail < 2) open(); }}
          >
            {labels[index]}
          </button>
          {size !== undefined && <span className="node-run-output-size">{formatBytes(size, t, i18n.language)}</span>}
        </div>
      ))}
      {hidden > 0 && (
        <ResultListButton results={results} label={t('canvas.allResults')} className="node-run-link node-run-more">
          {t('runFeedback.more', { count: hidden })}
        </ResultListButton>
      )}
    </div>
  );
}
