// The zoom controls in the canvas corner, with fit and arrange buttons. The
// built-in fit button would queue a fit on an empty canvas (see fitView in
// hooks/useCanvasCamera), so the canvas renders its own. A locked view has no
// zoom buttons; its fit button says the view is locked.
import { memo } from 'react';
import { ControlButton, Controls } from '@xyflow/react';
import { useTranslation } from 'react-i18next';
import Icon from '../ui/Icon';

function CanvasControls({ onFit, onArrange, locked }: { onFit: () => void; onArrange: () => void; locked: boolean }) {
  const { t } = useTranslation();
  return (
    <Controls showFitView={false} showZoom={!locked}>
      <ControlButton
        className="react-flow__controls-fitview"
        onClick={() => onFit()}
        title={t('canvas.menu.fitView')}
        aria-label={t('canvas.menu.fitView')}
      >
        <Icon name="fit" size={12} />
      </ControlButton>
      <ControlButton onClick={() => onArrange()} title={t('canvas.autoArrangeNodes')} aria-label={t('canvas.autoArrangeNodes')}>
        <span aria-hidden style={{ fontSize: 14, lineHeight: 1 }}>⤨</span>
      </ControlButton>
    </Controls>
  );
}

export default memo(CanvasControls);
