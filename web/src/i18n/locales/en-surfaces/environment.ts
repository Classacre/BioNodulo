// The environment strings. Only surfaces that load on first use show them. The
// modules that show them import this file, so the strings arrive in their
// chunk, before they first render.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  environment: {
    loadingEnvironments: 'Loading environments...',
    emptyTitle: 'No environments yet.',
    emptyHint: 'Run a workflow to create one.',
    showPackages: 'Show packages',
    collapsePackages: 'Collapse packages',
    renameAction: 'Rename',
    packageCount_one: '{{count}} package',
    packageCount_other: '{{count}} packages',
    renamedTo: "Renamed to '{{name}}'",
    renameFailed: 'Rename failed',
    deleteTitle: 'Delete environment?',
    deleteMessage: "Delete environment '{{name}}'? This cannot be undone.",
    deletedEnvironment: "Deleted environment '{{name}}'",
    deleteFailed: 'Delete failed',
    duplicatedEnvironment: "Duplicated '{{name}}'",
    duplicateFailed: 'Duplicate failed',
  },
});
