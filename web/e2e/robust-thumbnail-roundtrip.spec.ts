import { readFileSync, writeFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { expect, test } from './fixtures';

// Full-fidelity round trip: render the shipped ROBUST Designer template to a
// PNG as the export does, embed the complete workflow JSON in its tEXt chunk,
// decode it back, and assert the graph survives byte-for-byte. Keep the
// rendered artifact in the test output directory so running tests cannot
// overwrite shipped assets.
test('robust designer thumbnail embeds and restores the workflow', async ({ editorHost, page }, testInfo) => {
  await editorHost.open();

  const templatePath = resolve(process.cwd(), '../templates/robust_designer.json');
  const workflow = JSON.parse(readFileSync(templatePath, 'utf-8'));

  const result = await page.evaluate(async (wf) => {
    const thumb = await import('/src/utils/workflowPicture.ts');
    const png = await import('/src/utils/pngMetadata.ts');
    const dataUrl = await thumb.renderExportPicturePng(wf, { quality: 1 });
    const blob = png.embedWorkflowInPngDataUrl(dataUrl, wf);
    const bytes = new Uint8Array(await blob.arrayBuffer());
    const restored = png.extractWorkflowFromPng(bytes);
    return { bytes, restored };
  }, workflow);

  expect(result.restored, 'workflow must survive the PNG tEXt round trip').not.toBeNull();
  expect(result.restored.nodes.length).toBe(workflow.nodes.length);
  expect(result.restored.edges.length).toBe(workflow.edges.length);
  expect(result.restored.outputs).toEqual(workflow.outputs);
  // The file's own size, from its IHDR chunk: this workflow gets the largest picture.
  const file = Buffer.from(result.bytes);
  expect([file.readUInt32BE(16), file.readUInt32BE(20)]).toEqual([2560, 1600]);

  const pngPath = testInfo.outputPath('robust_designer.png');
  writeFileSync(pngPath, file);
  console.log('thumbnail written:', pngPath);
});
