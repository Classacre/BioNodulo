// The editor's chrome around the canvas: top bar, workflow tabs, rail, panels,
// runs drawer, console, status island and the modal hosts. It owns the layout
// (the layout atoms and what is derived from them) and the CSS variables the
// rest of the styles position against; the app supplies data and handlers.
// The grid in index.css places the top bar, tabs, rail and canvas, so those
// stay direct children of the shell element.

import { useState, type ComponentProps, type DragEventHandler, type ReactNode } from 'react';
import { useAtomValue } from 'jotai';
import { useTranslation } from 'react-i18next';
import BannerStack from './BannerStack';
import BottomConsole from './BottomConsole';
import ConsolePanelSlot from './ConsolePanelSlot';
import ErrorBoundary from './ErrorBoundary';
import LeftRail from './LeftRail';
import RunsDrawer from './RunsDrawer';
import TopBar, { type TopBarProps } from './TopBar';
import WorkflowTabs from './WorkflowTabs';
import DynamicIsland from './status-island/DynamicIsland';
import EmptyCanvasCard from '../canvas/EmptyCanvasCard';
import TransferWindow from '../cloud/TransferWindow';
import { CollabModals, type CollabModalContext } from '../modals/Modals';
import { CommandPaletteHost, ConfirmDialogHost } from '../ui';
import { useCommand } from '../../commands/useCommand';
import { hideConsole, setRunsDrawerOpen, showConsole } from '../../features/layout/layoutActions';
import { useShellLayout } from '../../features/layout/useShellLayout';
import { useWindowTitle } from '../../features/layout/useWindowTitle';
import { ModalHost, type ModalShell } from '../../features/modals/ModalHost';
import PanelDock from '../../features/panels/PanelDock';
import type { PanelHostContext } from '../../features/panels/panelRegistry';
import { focusModeAtom, runsDrawerOpenAtom } from '../../state/layoutAtoms';

export interface EditorShellProps {
  topBar: TopBarProps;
  tabs: ComponentProps<typeof WorkflowTabs>;
  /** What the runs drawer can do to a run; the shell opens and closes it. */
  runs: Omit<ComponentProps<typeof RunsDrawer>, 'open' | 'onClose'>;
  banners: Omit<ComponentProps<typeof BannerStack>, 'onOpenConsole'>;
  /** The workflow canvas. */
  canvas: ReactNode;
  /** The open workflow has no node yet: the canvas shows the ways to start. */
  canvasEmpty: boolean;
  onCanvasDragOver: DragEventHandler<HTMLDivElement>;
  onCanvasDrop: DragEventHandler<HTMLDivElement>;
  console: Omit<ComponentProps<typeof BottomConsole>, 'onClose' | 'canvasHeight' | 'onChromeFitsChange' | 'statusSlotRef'>;
  statusIsland: Omit<ComponentProps<typeof DynamicIsland>, 'portalTarget' | 'hidden'>;
  /** What the rail panels show and act on. */
  panelHost: PanelHostContext;
  modalShell: Omit<ModalShell, 'consoleExclusive' | 'aiDrawerRef'>;
  collabModals: Omit<CollabModalContext, 'consoleExclusive'>;
  /** Dialogs and overlays of features that live outside the chrome (sign-in, invites, DOI upload). */
  overlays?: ReactNode;
}

function FocusModeExit() {
  const { t } = useTranslation();
  const focusMode = useCommand('view.focusMode');
  return (
    <button
      type="button"
      className="focus-mode-exit"
      onClick={() => { void focusMode.run(); }}
      title={t('commandPalette.commands.view.exitFocusMode')}
    >
      {t('commandPalette.commands.view.exitFocusMode')} {focusMode.shortcut && <kbd>{focusMode.shortcut}</kbd>}
    </button>
  );
}

export default function EditorShell({
  topBar, tabs, runs, banners, canvas, canvasEmpty, onCanvasDragOver, onCanvasDrop, console: consoleProps,
  statusIsland, panelHost, modalShell, collabModals, overlays,
}: EditorShellProps) {
  const { t } = useTranslation();
  // Only whether the canvas controls still fit above the console reaches the
  // shell; the console writes its own height to --console-height.
  const [consoleChromeFits, setConsoleChromeFits] = useState(true);
  const [consoleStatusTarget, setConsoleStatusTarget] = useState<HTMLDivElement | null>(null);
  const { layout, className, style, aiDrawerRef } = useShellLayout({ consoleChromeFits });
  const runsDrawerOpen = useAtomValue(runsDrawerOpenAtom);
  const focusMode = useAtomValue(focusModeAtom);
  const { open: consoleOpen, exclusive: consoleExclusive } = layout.console;
  const activeTab = tabs.tabs[tabs.active];
  useWindowTitle(activeTab?.name ?? t('common.untitled'), Boolean(activeTab?.dirty));

  return (
    <div className={className} style={style}>
      <ConfirmDialogHost />
      <CommandPaletteHost />
      <TransferWindow />
      {overlays}

      <TopBar {...topBar} />
      <WorkflowTabs {...tabs} />
      <LeftRail />

      <ConsolePanelSlot suspended={consoleExclusive}>
        <RunsDrawer open={runsDrawerOpen} onClose={() => setRunsDrawerOpen(false)} {...runs} />
      </ConsolePanelSlot>

      <div className="main-canvas" onDragOver={onCanvasDragOver} onDrop={onCanvasDrop}>
        <BannerStack {...banners} onOpenConsole={showConsole} />
        {canvas}
        <EmptyCanvasCard visible={canvasEmpty} />
        <DynamicIsland {...statusIsland} portalTarget={consoleOpen ? consoleStatusTarget : null} hidden={focusMode} />
        <PanelDock host={panelHost} />
        {focusMode && <FocusModeExit />}
        {consoleOpen && (
          <ErrorBoundary name="console" variant="inline">
            <BottomConsole
              {...consoleProps}
              onClose={hideConsole}
              canvasHeight={layout.bounds.height}
              onChromeFitsChange={setConsoleChromeFits}
              statusSlotRef={setConsoleStatusTarget}
            />
          </ErrorBoundary>
        )}
      </div>

      <ErrorBoundary name={t('errorBoundary.dialogName')} variant="overlay">
        <CollabModals ctx={{ ...collabModals, consoleExclusive }} />
      </ErrorBoundary>
      <ModalHost shell={{ ...modalShell, consoleExclusive, aiDrawerRef }} />
    </div>
  );
}
