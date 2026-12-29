// The gettingStarted strings. Only surfaces that load on first use show them. The
// modules that show them import this file, so the strings arrive in their
// chunk, before they first render.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  gettingStarted: {
    title: 'Welcome to BioNodulo',
    languageLabel: 'Language',
    intro: 'A visual workflow builder for bioinformatics: build, run and share reproducible pipelines on a node canvas.',
    quickStartTitle: 'Quick start',
    quickStart: {
      template: 'Start from a template: open Templates in the left rail and pick one.',
      addNode: 'Double-click the canvas to add a node.',
      connect: "Drag from a node's output port to another node's input port to connect them.",
      run: 'Press <kbd>{{key}}</kbd> to run the workflow.',
      runButton: 'Press Run in the top bar to run the workflow.',
    },
    recentsTitle: 'Recent workflows',
    recentsAll: 'All',
    recentOpen: 'Open',
    recentOpenLabel: 'Open {{name}}',
    recentRemove: 'Remove',
    recentRemoveLabel: 'Remove {{name}} from recent workflows',
    recentEditTags: 'Tags',
    recentEditTagsLabel: 'Edit the tags of {{name}}',
    recentMeta: '{{source}} - {{nodes}} - {{age}}',
    recentSource: {
      template: 'Template',
      import: 'Import',
      collab: 'Collaboration',
      workspace: 'Files',
      manual: 'Manual',
    },
    recentNodeCount_one: '{{count}} node',
    recentNodeCount_other: '{{count}} nodes',
    recentJustNow: 'just now',
    recentMinutesAgo_one: '{{count}} min ago',
    recentMinutesAgo_other: '{{count}} min ago',
    recentHoursAgo_one: '{{count}} hr ago',
    recentHoursAgo_other: '{{count}} hr ago',
    recentDaysAgo_one: '{{count}} d ago',
    recentDaysAgo_other: '{{count}} d ago',
    recentTagsPlaceholder: 'tag1, tag2',
    recentTagsLabel: 'Edit tags (comma-separated)',
    linksTitle: 'Learn more',
    links: {
      docs: 'Documentation',
      releaseNotes: 'Release notes',
      reportIssue: 'Report a problem',
      opensInBrowser: '{{name}} (opens in your browser)',
    },
  },
});
