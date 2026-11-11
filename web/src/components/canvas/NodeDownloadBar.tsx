// Remote-input download progress for one node, drawn along the node's top
// edge. Shown on the node because a toast in the corner is both far from the
// work and easy to miss; toasts are reserved for the user's own uploads.
//
// It subscribes to this node's entry only, so a progress tick of one download
// re-renders one bar rather than every node on the canvas.
import { memo, useMemo } from 'react';
import { useAtomValue } from 'jotai';
import { selectAtom } from 'jotai/utils';
import { nodeDownloadProgressAtom } from '../../state/runAtoms';

function NodeDownloadBar({ nodeId }: { nodeId: string }) {
  const download = useAtomValue(useMemo(
    () => selectAtom(nodeDownloadProgressAtom, progress => progress[nodeId]),
    [nodeId],
  ));
  if (!download) return null;
  return (
    <div
      className={`bio-node-download ${download.total > 0 ? '' : 'is-indeterminate'}`}
      role="progressbar"
      aria-valuemin={0}
      aria-valuemax={download.total || undefined}
      aria-valuenow={download.total ? download.downloaded : undefined}
      title={download.url}
    >
      <div
        className="bio-node-download-fill"
        style={
          download.total > 0
            ? { width: `${Math.min(100, (download.downloaded / download.total) * 100)}%` }
            : undefined
        }
      />
    </div>
  );
}

export default memo(NodeDownloadBar);
