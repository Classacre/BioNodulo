// The doctor strings that only surfaces loaded on first use show. The
// modules that show them import this file, so the strings arrive in their
// chunk, before they first render. The doctor strings of the start-up path
// are in ../en.ts.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  doctor: {
    title: 'Workflow doctor',
    healthy: 'Workflow looks healthy',
    noIssues: 'No issues found. Everything looks wired up.',
    countError_one: '{{count}} error',
    countError_other: '{{count}} errors',
    countWarning_one: '{{count}} warning',
    countWarning_other: '{{count}} warnings',
    countInfo: '{{count}} info',
    jump: 'Jump',
    jumpTitle: 'Centre the canvas on this node',
    findings: {
      missingRequiredTitle: '{{node}}: required input "{{input}}" is unset',
      missingRequiredDetail: 'Connect an upstream output or set a default in the node editor.',
      unusedOutputsTitle: '{{node}} has unused outputs',
      unusedOutputsDetail: 'Connect to a downstream node, or remove if intentional.',
      externalToolsTitle: '{{node}} requires: {{tools}}',
      unknownWorkflowParameterTitle: '{{node}} references unknown workflow parameter "{{parameter}}" in {{path}}',
      unknownWorkflowParameterDetail: 'Declare this workflow parameter or update the placeholder name before running.',
      duplicateNodeIdTitle: 'Duplicate node id "{{nodeId}}"',
      duplicateNodeIdDetail: 'Node IDs must be unique before the workflow can be run reliably.',
      unknownNodeTypeTitle: 'Unknown node type "{{type}}"',
      unknownNodeTypeDetail: 'Install the node package or replace this node with a registered type.',
      danglingSourceEdgeTitle: 'Edge "{{edge}}" references missing source node "{{node}}"',
      danglingTargetEdgeTitle: 'Edge "{{edge}}" references missing target node "{{node}}"',
      danglingEdgeDetail: 'Remove the stale connection or reconnect it to an existing node.',
      emptyGraphTitle: 'Workflow is empty',
      emptyGraphDetail: 'Drop a template, drag a file from Files, or open Nodes to start.',
      noEdgesTitle: 'No connections between nodes',
      noEdgesDetail: 'Wire outputs to inputs by dragging between slots.',
    },
  },
});
