import { useTranslation } from 'react-i18next';
import Icon from '../../ui/Icon';
import { isDesktop, revealPath } from '../../../desktop/host';
import { toast } from '../../../state/notifications';
import '../../../i18n/locales/en-surfaces/runDetail';

/**
 * Selects a run's output folder in the system file manager. Only the desktop
 * app can; elsewhere there is no button. The shell refuses a folder outside
 * the workspace, and says why.
 */
export default function ShowInFolderButton({ path, compact = false }: { path: string; compact?: boolean }) {
  const { t } = useTranslation();
  if (!isDesktop()) return null;
  const reveal = () => {
    revealPath(path).catch((err: unknown) => {
      toast.error(t('runDetail.showInFolderFailed'), { message: err instanceof Error ? err.message : String(err) });
    });
  };
  return compact ? (
    <button
      type="button"
      className="btn btn-icon btn-sm"
      title={t('runDetail.showInFolderTitle')}
      aria-label={t('runDetail.showInFolderTitle')}
      onClick={reveal}
    >
      <Icon name="folder" size={12} />
    </button>
  ) : (
    <button type="button" className="btn btn-sm" title={t('runDetail.showInFolderTitle')} onClick={reveal}>
      <Icon name="folder" size={12} /> {t('runDetail.showInFolder')}
    </button>
  );
}
