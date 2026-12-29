import { describe, expect, it } from 'vitest';
import { isUsableCloudUpload, workspaceRelativePath } from '../utils/workspacePaths';

describe('workspace paths', () => {
  it('reads a path of the workspace API with forward slashes, the root as empty', () => {
    expect(workspaceRelativePath('data\\reads\\sample.fastq')).toBe('data/reads/sample.fastq');
    expect(workspaceRelativePath('data/counts.tsv')).toBe('data/counts.tsv');
    expect(workspaceRelativePath('.')).toBe('');
    expect(workspaceRelativePath('')).toBe('');
  });

  it('takes a verified upload as a run input, not one still pending or a run output', () => {
    const file = { key: 'uploads/team/reads.fastq', name: 'reads.fastq', size: 1, updatedAt: '', url: '' };
    expect(isUsableCloudUpload(file)).toBe(true);
    expect(isUsableCloudUpload({ ...file, verificationPending: false })).toBe(true);
    expect(isUsableCloudUpload({ ...file, verificationPending: true })).toBe(false);
    expect(isUsableCloudUpload({ ...file, key: 'outputs/run/report.html' })).toBe(false);
  });
});
