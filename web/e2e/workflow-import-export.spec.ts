import type { Request } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import { resolve } from 'node:path';
import { expect, test } from './fixtures';

const repoRoot = resolve(process.cwd(), '..');
const venvPython = resolve(repoRoot, process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python');
const python = process.env.BIONODULO_PYTHON || (existsSync(venvPython) ? venvPython : 'python');

// The browser still makes the real export/import requests and creates a real
// download. Only the server boundary is bridged: the two routes are called in a
// Python of their own, so no local daemon or cloud account is required for this
// test.
const converterBridge = String.raw`
import asyncio, json, sys, zipfile
from types import SimpleNamespace
from fastapi import HTTPException
from bionodulo.api.routes.workflow import workflow_export, workflow_import
from bionodulo.api.schemas import ImportWorkflowRequest, WorkflowExportRequest
from bionodulo.nodes.registry import NodeRegistry
sys.stdout.reconfigure(encoding='utf-8')
sent = json.loads(sys.stdin.buffer.read())
try:
    if sent['action'] == 'unzip':
        archive = zipfile.ZipFile(sent['file'])
        result = {'files': {name: archive.read(name).decode('utf-8') for name in archive.namelist()}}
    elif sent['action'] == 'export':
        state = SimpleNamespace(registry=NodeRegistry.create_isolated())
        result = asyncio.run(workflow_export(state, WorkflowExportRequest(**sent['body'])))
    else:
        result = asyncio.run(workflow_import(None, ImportWorkflowRequest(**sent['body'])))
except HTTPException as error:
    result = {'error': error.detail}
print(json.dumps(result))
`;

interface Converted {
  content?: string;
  files?: Record<string, string>;
  error?: string;
}

function convert(payload: unknown): Converted {
  return JSON.parse(execFileSync(python, ['-c', converterBridge], {
    cwd: repoRoot,
    input: JSON.stringify(payload),
    encoding: 'utf8',
    timeout: 20_000,
  })) as Converted;
}

const qcWorkflow = {
  id: 'original-workflow', version: '2.0', app: 'bionodulo', name: 'Portable QC', description: 'Round-trip fixture',
  nodes: [
    {
      id: 'qc', type: 'fastqc', position: [140, 180], params: { reads: 'sample.fastq', threads: 1 },
      node_info: { id: 'fastqc', display_name: 'FastQC', category: 'quality_control',
        input_types: { required: { reads: { type: 'FILE' } } }, return_names: ['report_dir'], return_types: ['FILE'],
        citation_urls: ['https://www.bioinformatics.babraham.ac.uk/projects/fastqc/'] },
    },
    {
      id: 'summary', type: 'multiqc', position: [440, 180], params: { filename: 'qc_report', title: 'Example QC', force: true },
      node_info: { id: 'multiqc', display_name: 'MultiQC', category: 'quality_control',
        input_types: { required: { reports: { type: 'FILE' } } }, return_names: ['report', 'data_dir'], return_types: ['FILE', 'FILE'],
        citation_dois: ['10.1093/bioinformatics/btw354'] },
    },
  ],
  edges: [{ id: 'qc-summary', from: { node: 'qc', output: 'report_dir' }, to: { node: 'summary', input: 'reports' } }],
  groups: [{ id: 'qc-group', name: 'QC', position: [100, 100], width: 500, height: 250, color: '#abcdef', collapsed: false }],
  outputs: {}, parameters: [{ name: 'sample', type: 'FILE', value: 'sample.fastq' }],
  provenance: { source: 'playwright-roundtrip' }, references: ['10.1093/bioinformatics/btw354'],
};

const withUnknownStep = { ...qcWorkflow, nodes: [...qcWorkflow.nodes, { id: 'mine', type: 'step_of_nobody', position: [700, 180], params: {} }] };

// The workflow is opened from this browser's storage; the converters answer
// the export and import requests, a refusal with its reason.
async function converterRoute(route: { request(): Request; fulfill(response: object): Promise<void> }) {
  const path = new URL(route.request().url()).pathname;
  const request = route.request().postDataJSON();
  const result = convert({ action: path.endsWith('/workflow/export') ? 'export' : 'import', body: request });
  await route.fulfill({ status: result.error ? 400 : 200, contentType: 'application/json',
    body: JSON.stringify(result.error ? { detail: result.error } : result) });
}

test.beforeEach(async ({ editorHost, page }, testInfo) => {
  editorHost.api({ '/host_status': { ready: true }, '/object_info': {} });
  editorHost.beforeLoad(async target => {
    await target.addInitScript(workflow => {
      localStorage.setItem('bionodulo.local.workflows', JSON.stringify({ workflows: [workflow], activeIndex: 0 }));
    }, testInfo.title.includes('not installed') ? withUnknownStep : qcWorkflow);
    await target.route(url => /\/api\/workflow\/(export|import)$/.test(url.pathname), converterRoute);
  });
  await editorHost.open('/');
  // Shortcuts are registered when React mounts, after DOMContentLoaded.
  await expect(page.getByRole('button', { name: /Export workflow/ })).toBeVisible();
});

for (const [label, format, main] of [
  ['Snakemake', 'snakemake', 'Snakefile'],
  ['Nextflow', 'nextflow', 'main.nf'],
  ['CWL', 'cwl', 'workflow.cwl'],
  ['Galaxy', 'galaxy', 'workflow.ga'],
] as const) {
  test(`downloads and reimports an unchanged ${format} export`, async ({ page }) => {
    test.setTimeout(60_000);
    await page.getByRole('button', { name: /Export workflow/ }).click();
    const exportDialog = page.getByRole('dialog', { name: 'Export workflow' });
    await expect(exportDialog).toBeVisible();
    // The format is converted as soon as its tab is chosen.
    await exportDialog.getByRole('tab', { name: label, exact: true }).click();
    const shown = exportDialog.getByRole('textbox', { name: `Content of ${main}` });
    await expect(shown).toHaveValue(/Portable QC/, { timeout: 20_000 });
    const downloadPromise = page.waitForEvent('download');
    await exportDialog.getByRole('button', { name: 'Download .zip' }).click();
    const download = await downloadPromise;
    const folder = `Portable QC-${format}`;
    expect(download.suggestedFilename()).toBe(`${folder}.zip`);
    const files = convert({ action: 'unzip', file: await download.path() }).files!;
    // The file to start comes first, and everything lies in one folder.
    expect(Object.keys(files)[0]).toBe(`${folder}/${main}`);
    expect(Object.keys(files)).toEqual(expect.arrayContaining([`${folder}/README.md`, `${folder}/workflow.json`]));
    expect(Object.keys(files).every(name => name.startsWith(`${folder}/`))).toBe(true);
    const content = files[`${folder}/${main}`];
    await expect(shown).toHaveValue(content);
    await exportDialog.getByRole('button', { name: 'Close' }).click();
    await page.keyboard.press('Control+i');
    const importDialog = page.getByRole('dialog', { name: 'Import workflow' });
    await expect(importDialog).toBeVisible();
    await importDialog.locator('input[type=file]').setInputFiles({ name: main, mimeType: 'text/plain', buffer: Buffer.from(content) });
    await expect(importDialog.getByRole('textbox', { name: 'Workflow source' })).toHaveValue(content);
    await importDialog.getByRole('button', { name: 'Import', exact: true }).click();
    await expect(importDialog).not.toBeVisible();
    await page.getByRole('button', { name: /Export workflow/ }).click();
    const restoredDialog = page.getByRole('dialog', { name: 'Export workflow' });
    await restoredDialog.getByRole('tab', { name: 'JSON', exact: true }).click();
    await expect(restoredDialog.getByRole('textbox')).toHaveValue(/"nodes"/);
    const restored = JSON.parse(await restoredDialog.getByRole('textbox').inputValue());
    // The original is still open in its tab, so the import is told apart by its name.
    expect(restored.name).toBe('Portable QC (2)');
    // The group the fixture lists, as an older build saved frames, was a frame
    // from the moment the workflow was opened, holding the nodes in it: the
    // round trip keeps that frame. The JSON file still carries a list of
    // groups, empty, for desktop builds that cannot open a file without one.
    const [frame, ...steps] = restored.nodes;
    expect(frame).toMatchObject({ id: 'qc-group', type: 'group', position: [100, 100], ui: { title: 'QC', color: '#abcdef' } });
    // What the editor knows of a step from the catalogue is not in an export.
    expect(steps).toEqual(qcWorkflow.nodes.map(({ node_info: _known, ...item }) => ({ ...item, parentId: 'qc-group' })));
    expect(restored.groups).toEqual([]);
    expect(restored.edges).toEqual(qcWorkflow.edges);
    expect(restored.parameters).toEqual(qcWorkflow.parameters);
    expect(restored.provenance).toEqual(qcWorkflow.provenance);
    expect(restored.references).toEqual(qcWorkflow.references);
    await restoredDialog.getByRole('button', { name: 'Close' }).click();
  });
}

test('names a step that is not installed and offers no download', async ({ page }) => {
  await page.getByRole('button', { name: /Export workflow/ }).click();
  const dialog = page.getByRole('dialog', { name: 'Export workflow' });
  await dialog.getByRole('tab', { name: 'CWL', exact: true }).click();
  await expect(dialog).toContainText('These steps are not installed here: step_of_nobody.', { timeout: 20_000 });
  await expect(dialog.getByRole('button', { name: 'Download .zip' })).toBeDisabled();
});

test('rejects a changed marked export with the converter detail visible', async ({ page }) => {
  const source = convert({ action: 'export', body: { workflow: qcWorkflow, format: 'snakemake' } }).content!;
  const changed = source.replace('Portable QC', 'Changed QC');
  expect(changed).not.toBe(source);
  await page.keyboard.press('Control+i');
  const importDialog = page.getByRole('dialog', { name: 'Import workflow' });
  await importDialog.locator('input[type=file]').setInputFiles({
    name: 'Snakefile', mimeType: 'text/plain', buffer: Buffer.from(changed),
  });
  await importDialog.getByRole('button', { name: 'Import', exact: true }).click();
  const alert = page.getByRole('dialog', { name: 'Notice' });
  await expect(alert).toContainText('Exported source or BioNodulo round-trip metadata changed');
  await expect(alert.getByRole('button', { name: 'OK' })).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(alert.getByRole('button', { name: 'OK' })).toBeFocused();
  await page.keyboard.press('Shift+Tab');
  await expect(alert.getByRole('button', { name: 'OK' })).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(alert).not.toBeVisible();
  await expect(importDialog).toBeVisible();
  await expect.poll(() => importDialog.evaluate(element => element.contains(document.activeElement))).toBe(true);
  await importDialog.getByRole('button', { name: 'Import', exact: true }).click();
  await expect(alert).toContainText('Exported source or BioNodulo round-trip metadata changed');
  await alert.getByRole('button', { name: 'OK' }).click();
  await expect(importDialog).toBeVisible();
  await expect.poll(() => importDialog.evaluate(element => element.contains(document.activeElement))).toBe(true);
});

test('keeps header actions and Run options visible after closing Export at narrow and desktop widths', async ({ page }) => {
  for (const width of [508, 1280]) {
    await page.setViewportSize({ width, height: 590 });
    const exportButton = page.getByRole('button', { name: /Export workflow/ });
    await exportButton.click();
    await page.getByRole('dialog', { name: 'Export workflow' }).getByRole('button', { name: 'Close' }).click();
    await expect(exportButton).toBeFocused();
    const bounds = await page.evaluate(() => {
      const shell = document.querySelector('.app-shell')!;
      const header = document.querySelector('.topbar')!;
      const rail = document.querySelector('.left-rail')!;
      const canvas = document.querySelector('.main-canvas')!;
      return {
        scrollLeft: shell.scrollLeft,
        header: header.getBoundingClientRect().toJSON(),
        rail: rail.getBoundingClientRect().toJSON(),
        canvas: canvas.getBoundingClientRect().toJSON(),
      };
    });
    expect(bounds.scrollLeft).toBe(0);
    expect(bounds.header.x).toBeGreaterThanOrEqual(0);
    expect(bounds.header.right).toBeLessThanOrEqual(width);
    expect(bounds.rail.x).toBeGreaterThanOrEqual(0);
    expect(bounds.canvas.x).toBeGreaterThanOrEqual(bounds.rail.right);
    const options = page.getByRole('button', { name: 'Run options' });
    await options.click();
    const menu = page.getByRole('menu');
    await expect(menu).toBeVisible();
    const menuBounds = await menu.boundingBox();
    expect(menuBounds!.x).toBeGreaterThanOrEqual(0);
    expect(menuBounds!.x + menuBounds!.width).toBeLessThanOrEqual(width);
    await options.click();
  }
});
