export interface NewWorkflowTabDeps {
  editorMode: boolean;
  newCloudWorkflow: () => Promise<unknown>;
  addTab: () => void;
}

/**
 * Action behind the tab strip "+" and the "New workflow tab" command. In the
 * cloud editor a local tab has no id, so it could not be saved, shared or
 * restored: it would look like a tab and lose the work.
 */
export function createNewWorkflowTab({ editorMode, newCloudWorkflow, addTab }: NewWorkflowTabDeps): () => void {
  return editorMode ? () => void newCloudWorkflow() : addTab;
}
