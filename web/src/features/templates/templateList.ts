// The template list the gallery shows and a ?template= link opens from: the
// host's /workflow_templates, or the templates bundled with the editor when
// the host cannot be reached.

import { apiGet } from '../../api/client';
import { listLocalTemplates } from '../../localTemplates';
import { logError } from '../../state/logging';
import type { TemplateInfo } from '../../types';

export type TemplateCardInfo = TemplateInfo & {
  thumbnail_url?: string;
  thumbnail?: string;
  preview_url?: string;
  preview_steps?: string[];
  updated_at?: string;
  usage_count?: number;
};

const DEFAULT_OTHER_CATEGORY = 'Other';

/** One entry of the host's list, with the defaults the cards rely on. */
function toCardInfo(raw: Record<string, unknown>): TemplateCardInfo {
  const filename = String(raw.filename ?? '');
  const stem = filename.replace('.json', '');
  return {
    id: String(raw.id || stem),
    name: String(raw.name || stem.replace(/_/g, ' ')),
    description: String(raw.description || ''),
    category: String(raw.category || DEFAULT_OTHER_CATEGORY),
    tags: Array.isArray(raw.tags) ? raw.tags.map(String) : [],
    tools: Array.isArray(raw.tools) ? raw.tools.map(String) : [],
    node_count: Number(raw.node_count) || 0,
    filename,
    thumbnail_url: (raw.thumbnail_url || raw.thumbnail || raw.preview_url || undefined) as string | undefined,
    updated_at: (raw.updated_at || raw.modified_at || raw.updatedAt || undefined) as string | undefined,
    usage_count: Number(raw.usage_count || raw.uses || 0),
    preview_steps: Array.isArray(raw.preview_steps) ? raw.preview_steps.map(String) : [],
  };
}

export interface TemplateList {
  templates: TemplateCardInfo[];
  /** The host's list could not be read and the bundled one is empty too. */
  failed: boolean;
}

export async function fetchTemplateList(): Promise<TemplateList> {
  try {
    const data = await apiGet<{ templates?: unknown[] }>('/workflow_templates');
    const templates = ((data?.templates || []) as Record<string, unknown>[]).map(toCardInfo);
    return { templates, failed: false };
  } catch (err) {
    logError('templates.load', err);
    const templates: TemplateCardInfo[] = await listLocalTemplates().catch(error => {
      logError('templates.local', error);
      return [];
    });
    return { templates, failed: templates.length === 0 };
  }
}
