// What a template needs before it can run, said on its card: nothing beyond
// the built-in nodes, or the external tools its nodes call.

import type { TFunction } from 'i18next';
import type { ObjectInfo, TemplateInfo } from '../../types';
import '../../i18n/locales/en-surfaces/templates';

/** How many names a card lists before it says "+N". */
export const SHOWN_TOOLS = 3;

// Types the editor draws itself and the catalogue does not describe; they
// need nothing.
const STRUCTURAL_TYPES = new Set(['note', 'group', 'subgraph']);

export interface TemplateNeeds {
  /**
   * What the template needs that the built-in nodes do not provide, in the
   * order first met: the external tools its node types require, and the id of
   * any node type the catalogue does not have (a node that is not installed).
   */
  tools: string[];
  builtinOnly: boolean;
}

/** What the node types a template lists need. */
export function templateNeeds(template: Pick<TemplateInfo, 'tools'>, objectInfo: ObjectInfo): TemplateNeeds {
  const tools: string[] = [];
  const add = (name: string) => { if (!tools.includes(name)) tools.push(name); };
  for (const type of template.tools ?? []) {
    if (STRUCTURAL_TYPES.has(type)) continue;
    const meta = Object.prototype.hasOwnProperty.call(objectInfo, type) ? objectInfo[type] : undefined;
    if (!meta) add(type);
    else (meta.requires_external_tools ?? []).forEach(add);
  }
  return { tools, builtinOnly: tools.length === 0 };
}

/** The card's line: "Built-in nodes only", or "Needs a, b, c" with "+N" for the rest. */
export function templateNeedsLabel(needs: TemplateNeeds, t: TFunction): string {
  if (needs.builtinOnly) return t('templates.builtinOnly');
  const tools = needs.tools.slice(0, SHOWN_TOOLS).join(', ');
  const more = needs.tools.length - SHOWN_TOOLS;
  return more > 0 ? t('templates.needsToolsMore', { tools, more }) : t('templates.needsTools', { tools });
}

/**
 * A tag as people read it: the node's name when the tag is a node id
 * (bp_blast reads "BLAST Search"), otherwise the tag with underscores as spaces.
 */
export function templateTagLabel(tag: string, objectInfo: ObjectInfo): string {
  return (Object.prototype.hasOwnProperty.call(objectInfo, tag) ? objectInfo[tag].display_name : '') || tag.replace(/_/g, ' ');
}
