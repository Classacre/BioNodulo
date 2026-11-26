// The templates strings that only surfaces loaded on first use show. The
// modules that show them import this file, so the strings arrive in their
// chunk, before they first render. The templates strings of the start-up path
// are in ../en.ts.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  templates: {
    title: 'Templates',
    searchPlaceholder: 'Search templates...',
    searchAria: 'Search templates',
    sortAria: 'Sort templates',
    sortBestMatch: 'Best match',
    sortName: 'Name',
    sortCategory: 'Category',
    sortNodeCount: 'Node count',
    sortUpdated: 'Updated',
    allCategories: 'All',
    otherCategory: 'Other',
    showCategoryTemplates: 'Show {{category}} templates',
    loadingTemplates: 'Loading templates',
    resultSummary: '{{shown}} of {{total}} templates',
    rankedByFuzzyMatch: 'Ranked by fuzzy match',
    errorPrefix: 'Error: {{message}}',
    loadFailed: 'Failed to load templates',
    loadTemplate: 'Load {{name}}',
    workflowPreviewSteps: 'Workflow preview steps',
    nodeCount_one: '{{count}} node',
    nodeCount_other: '{{count}} nodes',
    loadedBeforeTitle: "You've loaded this template before",
    usedCount: '{{count}}x used',
    noSearchMatches: 'No templates match your search.',
    workflowStepsSummary: '{{category}} workflow: {{steps}}',
    workflowTemplateSummary: '{{category}} workflow template',
    builtinOnly: 'Built-in nodes only',
    needsTools: 'Needs {{tools}}',
    needsToolsMore: 'Needs {{tools}} +{{more}}',
    startHere: 'Start here',
    needsToolsHeading: 'Needs tools',
    notFound: 'Template {{id}} was not found',
  },
});
