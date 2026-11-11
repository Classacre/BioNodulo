import { describe, expect, it, vi } from 'vitest';
import { createNewWorkflowTab } from '../features/workflow/newWorkflowTab';

/**
 * The tab strip "+" and the "New workflow tab" command must make a new, empty
 * workflow. In the cloud editor it used to open the "Open workflow" picker
 * instead, and a local tab there has no id, so it cannot be saved, shared or
 * restored on the next visit.
 */
describe('new workflow tab', () => {
  it('creates a cloud-backed workflow in the cloud editor', () => {
    const newCloudWorkflow = vi.fn().mockResolvedValue(undefined);
    const addTab = vi.fn();

    createNewWorkflowTab({ editorMode: true, newCloudWorkflow, addTab })();

    expect(newCloudWorkflow).toHaveBeenCalledOnce();
    expect(addTab).not.toHaveBeenCalled();
  });

  it('adds a local tab outside the cloud editor', () => {
    const newCloudWorkflow = vi.fn();
    const addTab = vi.fn();

    createNewWorkflowTab({ editorMode: false, newCloudWorkflow, addTab })();

    expect(addTab).toHaveBeenCalledOnce();
    expect(newCloudWorkflow).not.toHaveBeenCalled();
  });
});
