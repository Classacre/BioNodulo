// The paramBulk strings that only surfaces loaded on first use show. The
// modules that show them import this file, so the strings arrive in their
// chunk, before they first render. The paramBulk strings of the start-up path
// are in ../en.ts.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  paramBulk: {
    title: 'Bulk parameter edit',
    headerLead: 'Editing parameters shared by',
    selectedNode_one: 'selected node',
    selectedNode_other: 'selected nodes',
    noCommonInline: 'No parameters are common to every selected node.',
    noCommonBody: "The selected nodes don't share any parameter keys. Pick nodes of the same type (or a compatible subset) to bulk-edit.",
    applyToNodes_one: 'Apply to {{count}} node',
    applyToNodes_other: 'Apply to {{count}} nodes',
    resetFieldTitle: "Don't change this parameter",
    variesPlaceholder: '[varies]',
    clearedPlaceholder: '[cleared]',
    notABoolean: 'Enter true or false',
    notAChoice: 'Enter one of: {{options}}',
    notChoices: 'Enter one or more, separated by commas: {{options}}',
    linkedOn: 'Set by a link on {{nodes}}: not changed there',
    appliedTitle: 'Bulk edit applied',
    appliedParamCount_one: '{{count}} param',
    appliedParamCount_other: '{{count}} params',
    appliedNodeCount_one: '{{count}} node',
    appliedNodeCount_other: '{{count}} nodes',
    appliedMessage: '{{params}} -> {{nodes}}',
  },
});
