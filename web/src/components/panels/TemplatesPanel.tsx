import { useEffect, useMemo, useRef, useState } from 'react';
import type { FormEvent, KeyboardEvent } from 'react';
import Fuse from 'fuse.js';
import type { TFunction } from 'i18next';
import { useTranslation } from 'react-i18next';
import type { TemplateInfo } from '../../types';
import Icon from '../ui/Icon';
import Dialog from '../ui/Dialog';
import { listLocalTemplates } from '../../localTemplates';
import { nodeCategoryDisplayLabel } from '../../utils/nodeCategories';
import { getTemplateUsageMap, recordTemplateUse, subscribeTemplateUsage } from '../../state/templateUsage';
import { getOrRenderTemplateThumbnail } from '../../state/templateThumbnails';
import { apiGet } from '../../api/client';
import { logError } from '../../state/logging';

export type TemplateSortMode = 'ranked' | 'name' | 'category' | 'node_count' | 'recent';

export interface TemplateSaveDraft {
  name: string;
  description: string;
  category: string;
  tags: string[];
}

type TemplateCardInfo = TemplateInfo & {
  thumbnail_url?: string;
  thumbnail?: string;
  preview_url?: string;
  preview_steps?: string[];
  updated_at?: string;
  usage_count?: number;
};

interface TemplatesPanelProps {
  onClose: () => void;
  /** Loads the template. Returning (or resolving) false means the user kept the open workflow. */
  onLoadTemplate: (template: TemplateInfo) => void | boolean | Promise<void | boolean>;
  onSaveTemplate?: (draft: TemplateSaveDraft) => void | Promise<void>;
  isSavingTemplate?: boolean;
  showSaveTemplateAction?: boolean;
  saveTemplateInitialName?: string;
  saveTemplateInitialDescription?: string;
}

interface RankedTemplate {
  template: TemplateCardInfo;
  score: number;
}

const SORT_LABEL_KEYS: Record<TemplateSortMode, string> = {
  ranked: 'templates.sortBestMatch',
  name: 'templates.sortName',
  category: 'templates.sortCategory',
  node_count: 'templates.sortNodeCount',
  recent: 'templates.sortUpdated',
};

const ALL_CATEGORY = '__all__';
const DEFAULT_CUSTOM_CATEGORY = 'Custom';
const DEFAULT_OTHER_CATEGORY = 'Other';

function normalizeTags(input: string): string[] {
  return input.split(',')
    .map(tag => tag.trim())
    .filter(Boolean);
}

function templateThumbnailUrl(template: TemplateCardInfo): string | undefined {
  // The shared app can render thumbnails from workflow JSON without a second
  // authenticated image transport inside the host sandbox.
  if (document.documentElement.dataset.mcpApp === 'true') return undefined;
  return template.thumbnail_url || template.thumbnail || template.preview_url;
}

function scoreTemplate(template: TemplateCardInfo, searchScore: number, index: number, localUsage: number): number {
  const hasDescription = template.description.trim().length > 0 ? 0.08 : 0;
  const tagDepth = Math.min(template.tags.length, 6) * 0.015;
  const toolDepth = Math.min(template.tools.length, 6) * 0.01;
  const nodeBalance = template.node_count > 0 ? Math.min(template.node_count, 12) * 0.006 : 0;
  const usageBoost = Math.min(template.usage_count || 0, 10) * 0.006;
  // Local usage carries more weight than server usage_count: it reflects what
  // *this* user reaches for, not a global popularity score. Cap at 20 so a
  // single power-user template doesn't sit on top forever.
  const localUsageBoost = Math.min(localUsage, 20) * 0.012;
  const positionalPenalty = index * 0.002;
  const base = 1 - Math.min(searchScore, 1);
  return Math.max(0, Math.min(1, base + hasDescription + tagDepth + toolDepth + nodeBalance + usageBoost + localUsageBoost - positionalPenalty));
}

function templateSummary(template: TemplateCardInfo, t: TFunction): string {
  const category = templateCategoryLabel(template.category, t);
  if (template.description.trim()) return template.description;
  const steps = template.preview_steps?.slice(0, 3).join(' -> ');
  return steps
    ? t('templates.workflowStepsSummary', { category, steps })
    : t('templates.workflowTemplateSummary', { category });
}

function compactStep(step: string): string {
  return step.replace(/_/g, ' ').replace(/\s+/g, ' ').trim();
}

function templateCategoryLabel(category: string | undefined, t: TFunction): string {
  return nodeCategoryDisplayLabel(category, t, t('templates.otherCategory'));
}

function templateSaveCategoryValue(category: string, t: TFunction): string {
  return category === DEFAULT_CUSTOM_CATEGORY ? t('templates.customCategory') : category;
}

function templateSaveCategoryCanonical(category: string, t: TFunction): string {
  const trimmed = category.trim();
  if (!trimmed || trimmed === t('templates.customCategory')) return DEFAULT_CUSTOM_CATEGORY;
  return trimmed;
}

function sortRankedTemplates(items: RankedTemplate[], mode: TemplateSortMode): RankedTemplate[] {
  const next = [...items];
  next.sort((a, b) => {
    if (mode === 'name') return a.template.name.localeCompare(b.template.name);
    if (mode === 'category') {
      const category = a.template.category.localeCompare(b.template.category);
      return category || a.template.name.localeCompare(b.template.name);
    }
    if (mode === 'node_count') return b.template.node_count - a.template.node_count || a.template.name.localeCompare(b.template.name);
    if (mode === 'recent') {
      const aTime = a.template.updated_at ? Date.parse(a.template.updated_at) : 0;
      const bTime = b.template.updated_at ? Date.parse(b.template.updated_at) : 0;
      return bTime - aTime || a.template.name.localeCompare(b.template.name);
    }
    return b.score - a.score || a.template.name.localeCompare(b.template.name);
  });
  return next;
}

function TemplateThumbnail({ template }: { template: TemplateCardInfo }) {
  const url = templateThumbnailUrl(template);
  const initials = template.name.split(/\s+/).filter(Boolean).slice(0, 2).map(part => part[0]?.toUpperCase()).join('') || 'T';

  // When no server-supplied thumbnail URL exists, fetch the workflow JSON and
  // render an in-browser PNG (with the workflow embedded via tEXt) so a drag
  // off the card lands a workflow-bearing PNG identical to an export.
  const [renderedUrl, setRenderedUrl] = useState<string | null>(null);
  useEffect(() => {
    if (url || !template.filename) return;
    let cancelled = false;
    apiGet<{ workflow?: unknown; nodes?: unknown[] }>(
      `/workflow_templates/${encodeURIComponent(template.filename)}`,
    )
      .then(async data => {
        if (cancelled) return;
        const workflow = (data.workflow ?? data) as unknown;
        if (!workflow || typeof workflow !== 'object') return;
        const result = await getOrRenderTemplateThumbnail(template.id, workflow as never);
        if (result && !cancelled) setRenderedUrl(result.objectUrl);
      })
      .catch(() => { /* network/parse error — fall back to initials block */ });
    return () => { cancelled = true; };
  }, [url, template.id, template.filename]);

  const finalUrl = url || renderedUrl;

  return (
    <div className="template-thumbnail" aria-hidden="true">
      {finalUrl ? (
        <img src={finalUrl} alt="" onError={event => { (event.currentTarget as HTMLImageElement).style.display = 'none'; }} />
      ) : (
        <div className="template-thumbnail-generated">
          <span className="template-thumbnail-initials">{initials}</span>
          <span className="template-thumbnail-line line-a" />
          <span className="template-thumbnail-line line-b" />
          <span className="template-thumbnail-node node-a" />
          <span className="template-thumbnail-node node-b" />
          <span className="template-thumbnail-node node-c" />
        </div>
      )}
    </div>
  );
}

function TemplateSkeletons() {
  return (
    <div className="template-grid">
      {[0, 1, 2, 3].map(index => (
        <div key={index} className="template-card template-card-skeleton">
          <div className="template-skeleton-thumb" />
          <div className="template-skeleton-line wide" />
          <div className="template-skeleton-line" />
          <div className="template-skeleton-tags">
            <span />
            <span />
            <span />
          </div>
        </div>
      ))}
    </div>
  );
}

export default function TemplatesPanel({
  onClose,
  onLoadTemplate,
  onSaveTemplate,
  isSavingTemplate = false,
  showSaveTemplateAction = false,
  saveTemplateInitialName = '',
  saveTemplateInitialDescription = '',
}: TemplatesPanelProps) {
  const { t } = useTranslation();
  const [templates, setTemplates] = useState<TemplateCardInfo[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState('');
  const [catFilter, setCatFilter] = useState<string>(ALL_CATEGORY);
  const [sortMode, setSortMode] = useState<TemplateSortMode>('ranked');
  const [saveOpen, setSaveOpen] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saveDraft, setSaveDraft] = useState({
    name: saveTemplateInitialName,
    description: saveTemplateInitialDescription,
    category: DEFAULT_CUSTOM_CATEGORY,
    tags: '',
  });
  // The gallery opens ready for typing: focus starts in the search field, not
  // on Close, where the first Space of a query would dismiss the dialog.
  const searchInputRef = useRef<HTMLInputElement | null>(null);
  useEffect(() => {
    searchInputRef.current?.focus({ preventScroll: true });
  }, []);

  // Re-render on local usage changes so the "ranked" sort picks up freshly-
  // loaded templates without a page refresh.
  const [usageVersion, setUsageVersion] = useState(0);
  useEffect(() => subscribeTemplateUsage(() => setUsageVersion(v => v + 1)), []);
  const localUsageMap = useMemo(() => getTemplateUsageMap(), [usageVersion]);

  useEffect(() => {
    let cancelled = false;
    apiGet<{ templates?: unknown[] }>('/workflow_templates')
      .then(data => {
        if (cancelled) return;
        const items: TemplateCardInfo[] = ((data.templates || []) as Record<string, unknown>[]).map((t: any) => ({
          id: t.id || t.filename.replace('.json', ''),
          name: t.name || t.filename.replace('.json', '').replace(/_/g, ' '),
          description: t.description || '',
          category: t.category || DEFAULT_OTHER_CATEGORY,
          tags: t.tags || [],
          tools: t.tools || [],
          node_count: t.node_count || 0,
          filename: t.filename,
          thumbnail_url: t.thumbnail_url || t.thumbnail || t.preview_url,
          updated_at: t.updated_at || t.modified_at || t.updatedAt,
          usage_count: Number(t.usage_count || t.uses || 0),
          preview_steps: Array.isArray(t.preview_steps) ? t.preview_steps : [],
        }));
        setTemplates(items);
        setLoading(false);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        logError('templates.load', err);
        const localTemplates = listLocalTemplates() as TemplateCardInfo[];
        setTemplates(localTemplates);
        setError(localTemplates.length > 0 ? null : 'templates.loadFailed');
        setLoading(false);
      });
    return () => { cancelled = true; };
  }, []);

  const categories = useMemo(
    () => [ALL_CATEGORY, ...Array.from(new Set(templates.map(t => t.category))).sort((a, b) => a.localeCompare(b))],
    [templates],
  );

  const fuse = useMemo(() => new Fuse(templates, {
    includeScore: true,
    ignoreLocation: true,
    threshold: 0.38,
    keys: [
      { name: 'name', weight: 0.35 },
      { name: 'description', weight: 0.24 },
      { name: 'category', weight: 0.16 },
      { name: 'tags', weight: 0.14 },
      { name: 'tools', weight: 0.11 },
    ],
  }), [templates]);

  const rankedTemplates = useMemo(() => {
    const q = filter.trim();
    const localUsageFor = (id: string) => localUsageMap[id]?.count ?? 0;
    const base: RankedTemplate[] = q
      ? fuse.search(q).map((result, index) => ({
        template: result.item,
        score: scoreTemplate(result.item, result.score ?? 0, index, localUsageFor(result.item.id)),
      }))
      : templates.map((template, index) => ({
        template,
        score: scoreTemplate(template, 0.18, index, localUsageFor(template.id)),
      }));

    const categoryFiltered = base.filter(item => catFilter === ALL_CATEGORY || item.template.category === catFilter);
    return sortRankedTemplates(categoryFiltered, sortMode);
  }, [sortMode, catFilter, filter, fuse, templates, localUsageMap]);

  const loadTemplate = (template: TemplateCardInfo) => {
    void Promise.resolve(onLoadTemplate(template)).then(loaded => {
      // Declined: nothing was loaded, so the gallery stays open as it was.
      if (loaded === false) return;
      recordTemplateUse(template.id);
      onClose();
    }).catch((err: unknown) => {
      logError('templates.loadTemplate', err);
    });
  };

  // Enter loads the first card in the current order, like clicking it.
  const handleSearchKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key !== 'Enter' || event.nativeEvent.isComposing) return;
    const first = rankedTemplates[0];
    if (loading || !first) return;
    event.preventDefault();
    loadTemplate(first.template);
  };

  const handleSaveTemplate = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const name = saveDraft.name.trim();
    if (!name) {
      setSaveError(t('templates.nameRequired'));
      return;
    }
    if (!onSaveTemplate) return;

    setSaveError(null);
    await onSaveTemplate({
      name,
      description: saveDraft.description.trim(),
      category: templateSaveCategoryCanonical(saveDraft.category, t),
      tags: normalizeTags(saveDraft.tags),
    });
    setSaveOpen(false);
  };

  const showSaveAction = showSaveTemplateAction || Boolean(onSaveTemplate);

  return (
    <Dialog
      title={t('templates.title')}
      onClose={onClose}
      width={980}
      // Centred, so twice the header height off the window keeps the dialog
      // clear of the top bar and the workflow tabs.
      maxHeight="min(86vh, calc(100vh - 160px))"
      className="templates-menu-dialog templates-panel"
      header={(
        <div className="template-header-actions">
          {showSaveAction && (
            <button
              className="btn btn-sm template-save-trigger"
              type="button"
              onClick={() => setSaveOpen(open => !open)}
              disabled={!onSaveTemplate || isSavingTemplate}
              title={onSaveTemplate ? t('templates.saveWorkflowAsTemplate') : t('templates.saveTemplateUnavailable')}
            >
              <Icon name="template" size={13} />
              {t('templates.saveAction')}
            </button>
          )}
        </div>
      )}
    >
      <div className="templates-menu-body">
        {saveOpen && (
          <form className="template-save-form" onSubmit={handleSaveTemplate}>
            <input
              className="text-input"
              value={saveDraft.name}
              onChange={event => setSaveDraft(prev => ({ ...prev, name: event.target.value }))}
              placeholder={t('templates.templateNamePlaceholder')}
              disabled={isSavingTemplate}
            />
            <textarea
              className="text-input"
              value={saveDraft.description}
              onChange={event => setSaveDraft(prev => ({ ...prev, description: event.target.value }))}
              placeholder={t('templates.descriptionPlaceholder')}
              rows={2}
              disabled={isSavingTemplate}
            />
            <div className="template-save-row">
              <input
                className="text-input"
                value={templateSaveCategoryValue(saveDraft.category, t)}
                onChange={event => setSaveDraft(prev => ({ ...prev, category: event.target.value }))}
                placeholder={t('templates.categoryPlaceholder')}
                disabled={isSavingTemplate}
              />
              <input
                className="text-input"
                value={saveDraft.tags}
                onChange={event => setSaveDraft(prev => ({ ...prev, tags: event.target.value }))}
                placeholder={t('templates.tagsPlaceholder')}
                disabled={isSavingTemplate}
              />
            </div>
            {saveError && <div className="template-save-error">{saveError}</div>}
            <div className="template-save-actions">
              <button className="btn btn-sm btn-ghost" type="button" onClick={() => setSaveOpen(false)} disabled={isSavingTemplate}>
                {t('templates.cancel')}
              </button>
              <button className="btn btn-sm btn-primary" type="submit" disabled={isSavingTemplate || !onSaveTemplate}>
                {isSavingTemplate ? t('templates.saving') : t('templates.saveTemplate')}
              </button>
            </div>
          </form>
        )}

        <div className="template-toolbar">
          <div className="node-search-wrap template-search-wrap">
            <input
              ref={searchInputRef}
              className="palette-search node-search-input"
              placeholder={t('templates.searchPlaceholder')}
              value={filter}
              onChange={e => setFilter(e.target.value)}
              onKeyDown={handleSearchKeyDown}
              aria-label={t('templates.searchAria')}
            />
            <span className="node-search-icon"><Icon name="search" size={14} /></span>
          </div>
          <select
            className="select-input template-sort-select"
            value={sortMode}
            onChange={event => setSortMode(event.target.value as TemplateSortMode)}
            title={t('templates.sortAria')}
            aria-label={t('templates.sortAria')}
          >
            {(Object.keys(SORT_LABEL_KEYS) as TemplateSortMode[]).map(mode => (
              <option key={mode} value={mode}>{t(SORT_LABEL_KEYS[mode])}</option>
            ))}
          </select>
        </div>

        <div className="template-category-tabs">
          {categories.map(c => {
            const categoryLabel = c === ALL_CATEGORY ? t('templates.allCategories') : templateCategoryLabel(c, t);
            return (
            <button
              key={c}
              className={`env-type-tab ${catFilter === c ? 'active' : ''}`}
              onClick={() => setCatFilter(c)}
              title={t('templates.showCategoryTemplates', { category: categoryLabel })}
            >
              {categoryLabel}
            </button>
            );
          })}
        </div>
        <div className="template-result-summary">
          <span>{loading ? t('templates.loadingTemplates') : t('templates.resultSummary', { shown: rankedTemplates.length, total: templates.length })}</span>
          {!loading && filter.trim() && <span>{t('templates.rankedByFuzzyMatch')}</span>}
        </div>
        {loading && <TemplateSkeletons />}
        {error && <div className="template-error">{t('templates.errorPrefix', { message: t(error) })}</div>}
        {!loading && !error && (
          <div className="template-grid">
            {rankedTemplates.map(({ template }) => {
              const localUses = localUsageMap[template.id]?.count ?? 0;
              return (
              <button
                key={template.id}
                className="template-card"
                type="button"
                onClick={() => loadTemplate(template)}
                title={t('templates.loadTemplate', { name: template.name })}
              >
                <TemplateThumbnail template={template} />
                <div className="template-card-content">
                  <div className="template-card-header">
                    <h4>{template.name}</h4>
                  </div>
                  <p>{templateSummary(template, t)}</p>
                  <div className="template-steps" aria-label={t('templates.workflowPreviewSteps')}>
                    {(template.preview_steps?.length ? template.preview_steps : template.tools).slice(0, 4).map(step => (
                      <span key={step}>{compactStep(step)}</span>
                    ))}
                  </div>
                  <div className="template-card-meta">
                    <span>{templateCategoryLabel(template.category, t)}</span>
                  </div>
                  <div className="tags">
                    {template.tags.slice(0, 2).map(tag => <span key={tag} className="template-tag">{tag}</span>)}
                    <span className="template-tag template-tag-muted">{t('templates.nodeCount', { count: template.node_count })}</span>
                    {localUses > 0 && (
                      <span className="template-tag template-tag-used" title={t('templates.loadedBeforeTitle')}>
                        {t('templates.usedCount', { count: localUses })}
                      </span>
                    )}
                  </div>
                </div>
              </button>
              );
            })}
            {rankedTemplates.length === 0 && <div className="template-empty">{t('templates.noSearchMatches')}</div>}
          </div>
        )}
      </div>
    </Dialog>
  );
}
