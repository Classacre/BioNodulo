import '../../styles/ux/first-run.css';
import { useEffect, useMemo, useRef, useState } from 'react';
import type { KeyboardEvent } from 'react';
import Fuse from 'fuse.js';
import { useAtomValue } from 'jotai';
import type { TFunction } from 'i18next';
import { useTranslation } from 'react-i18next';
import type { ObjectInfo, TemplateInfo } from '../../types';
import Icon from '../ui/Icon';
import Dialog from '../ui/Dialog';
import { nodeCategoryDisplayLabel } from '../../utils/nodeCategories';
import { getTemplateUsageMap, recordTemplateUse, subscribeTemplateUsage } from '../../state/templateUsage';
import { getOrRenderTemplateThumbnail } from '../../state/templateThumbnails';
import { apiGet } from '../../api/client';
import { isMcpApp } from '../../mcp/hostUtils';
import { logError } from '../../state/logging';
import { missingTemplateAtom } from '../../features/templates/templateDeepLink';
import { fetchTemplateList, type TemplateCardInfo } from '../../features/templates/templateList';
import { templateNeeds, templateNeedsLabel, templateTagLabel, type TemplateNeeds } from '../../features/templates/templateRequirements';
import '../../i18n/locales/en-surfaces/templates';

export type TemplateSortMode = 'ranked' | 'name' | 'category' | 'node_count' | 'recent';

interface TemplatesPanelProps {
  onClose: () => void;
  /** Loads the template. Returning (or resolving) false means the user kept the open workflow. */
  onLoadTemplate: (template: TemplateInfo) => void | boolean | Promise<void | boolean>;
  /** The node catalogue: what each template's nodes need, and the names of tags that are node ids. */
  objectInfo?: ObjectInfo;
}

interface RankedTemplate {
  template: TemplateCardInfo;
  score: number;
  /** How directly the search names the template; 0 without a search. See matchTier. */
  tier: number;
  /** Null until the node catalogue has loaded. */
  needs: TemplateNeeds | null;
}

const NO_CATALOGUE: ObjectInfo = {};

const SORT_LABEL_KEYS: Record<TemplateSortMode, string> = {
  ranked: 'templates.sortBestMatch',
  name: 'templates.sortName',
  category: 'templates.sortCategory',
  node_count: 'templates.sortNodeCount',
  recent: 'templates.sortUpdated',
};

const ALL_CATEGORY = '__all__';

function templateThumbnailUrl(template: TemplateCardInfo): string | undefined {
  // The shared app can render thumbnails from workflow JSON without a second
  // authenticated image transport inside the host sandbox.
  if (isMcpApp(document, window.location.search)) return undefined;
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

/**
 * How directly a search names a template: 0 in its name, 1 in a tag, tool or
 * category, 2 only in other text (the description) or by a near miss. A
 * template whose name carries the search ranks above one that merely mentions
 * it in a long description.
 */
export function matchTier(template: TemplateCardInfo, query: string): number {
  const needle = query.trim().toLowerCase();
  if (!needle) return 0;
  if (template.name.toLowerCase().includes(needle)) return 0;
  const named = [...template.tags, ...template.tools, template.category];
  return named.some(value => value.toLowerCase().includes(needle)) ? 1 : 2;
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
    return a.tier - b.tier || b.score - a.score || a.template.name.localeCompare(b.template.name);
  });
  return next;
}

function TemplateThumbnail({ template, objectInfo }: { template: TemplateCardInfo; objectInfo: ObjectInfo }) {
  const url = templateThumbnailUrl(template);
  const initials = template.name.split(/\s+/).filter(Boolean).slice(0, 2).map(part => part[0]?.toUpperCase()).join('') || 'T';

  // When no server-supplied thumbnail URL exists, fetch the workflow JSON and
  // render an in-browser PNG (with the workflow embedded via tEXt) so a drag
  // off the card lands a workflow-bearing PNG identical to an export. Templates
  // carry no node metadata, so the catalogue colours and sizes its nodes; a
  // card drawn before the catalogue arrived is drawn again once it has.
  const [renderedUrl, setRenderedUrl] = useState<string | null>(null);
  const catalogue = Object.keys(objectInfo).length > 0 ? objectInfo : undefined;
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
        const result = await getOrRenderTemplateThumbnail(template.id, workflow as never, catalogue);
        if (result && !cancelled) setRenderedUrl(result.objectUrl);
      })
      .catch(() => { /* network/parse error — fall back to initials block */ });
    return () => { cancelled = true; };
  }, [url, template.id, template.filename, catalogue]);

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

interface TemplateCardProps {
  template: TemplateCardInfo;
  needs: TemplateNeeds | null;
  objectInfo: ObjectInfo;
  localUses: number;
  onLoad: () => void;
}

// An article with one button, the name. The button's hit area covers the card
// (first-run.css), so a click anywhere on the card loads the template without
// putting the card's text inside a button.
function TemplateCard({ template, needs, objectInfo, localUses, onLoad }: TemplateCardProps) {
  const { t } = useTranslation();
  return (
    <article className="template-card">
      <TemplateThumbnail template={template} objectInfo={objectInfo} />
      <div className="template-card-content">
        <div className="template-card-header">
          <h4>
            <button
              type="button"
              className="template-card-open"
              onClick={onLoad}
              title={t('templates.loadTemplate', { name: template.name })}
            >
              {template.name}
            </button>
          </h4>
        </div>
        <p>{templateSummary(template, t)}</p>
        {needs && (
          <div className={`template-needs${needs.builtinOnly ? ' is-builtin' : ''}`}>{templateNeedsLabel(needs, t)}</div>
        )}
        <div className="template-steps" aria-label={t('templates.workflowPreviewSteps')}>
          {(template.preview_steps?.length ? template.preview_steps : template.tools).slice(0, 4).map(step => (
            <span key={step}>{compactStep(step)}</span>
          ))}
        </div>
        <div className="template-card-meta">
          <span>{templateCategoryLabel(template.category, t)}</span>
        </div>
        <div className="tags">
          {template.tags.slice(0, 2).map(tag => <span key={tag} className="template-tag">{templateTagLabel(tag, objectInfo)}</span>)}
          <span className="template-tag template-tag-muted">{t('templates.nodeCount', { count: template.node_count })}</span>
          {localUses > 0 && (
            <span className="template-tag template-tag-used" title={t('templates.loadedBeforeTitle')}>
              {t('templates.usedCount', { count: localUses })}
            </span>
          )}
        </div>
      </div>
    </article>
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
  objectInfo = NO_CATALOGUE,
}: TemplatesPanelProps) {
  const { t } = useTranslation();
  const [templates, setTemplates] = useState<TemplateCardInfo[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState('');
  const [catFilter, setCatFilter] = useState<string>(ALL_CATEGORY);
  const [sortMode, setSortMode] = useState<TemplateSortMode>('ranked');
  const missingTemplate = useAtomValue(missingTemplateAtom);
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
    void fetchTemplateList().then(({ templates: items, failed }) => {
      if (cancelled) return;
      setTemplates(items);
      setError(failed ? 'templates.loadFailed' : null);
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
    // At 0.38 a three-letter search such as "rna" tolerated a wrong letter and matched
    // inside almost any description (20 of 23 templates). 0.3 keeps a slip in a
    // longer word forgiven and asks short searches to match exactly.
    threshold: 0.3,
    keys: [
      { name: 'name', weight: 0.35 },
      { name: 'description', weight: 0.24 },
      { name: 'category', weight: 0.16 },
      { name: 'tags', weight: 0.14 },
      { name: 'tools', weight: 0.11 },
    ],
  }), [templates]);

  // What a template needs is known once the catalogue is: until then the
  // cards say nothing about it rather than something untrue.
  const catalogueLoaded = Object.keys(objectInfo).length > 0;
  const rankedTemplates = useMemo(() => {
    const q = filter.trim();
    const localUsageFor = (id: string) => localUsageMap[id]?.count ?? 0;
    const needsOf = (template: TemplateCardInfo) => (catalogueLoaded ? templateNeeds(template, objectInfo) : null);
    const base: RankedTemplate[] = q
      ? fuse.search(q).map((result, index) => ({
        template: result.item,
        score: scoreTemplate(result.item, result.score ?? 0, index, localUsageFor(result.item.id)),
        tier: matchTier(result.item, q),
        needs: needsOf(result.item),
      }))
      : templates.map((template, index) => ({
        template,
        score: scoreTemplate(template, 0.18, index, localUsageFor(template.id)),
        tier: 0,
        needs: needsOf(template),
      }));

    const categoryFiltered = base.filter(item => catFilter === ALL_CATEGORY || item.template.category === catFilter);
    return sortRankedTemplates(categoryFiltered, sortMode);
  }, [sortMode, catFilter, filter, fuse, templates, localUsageMap, catalogueLoaded, objectInfo]);

  // In the default order (best match, no search) the templates that run with
  // the built-in nodes alone come first, under their own heading.
  const sections = useMemo(() => {
    if (sortMode !== 'ranked' || filter.trim() || !catalogueLoaded) {
      return [{ key: 'all', titleKey: null, items: rankedTemplates }];
    }
    return [
      { key: 'builtin', titleKey: 'templates.startHere', items: rankedTemplates.filter(item => item.needs?.builtinOnly) },
      { key: 'tools', titleKey: 'templates.needsToolsHeading', items: rankedTemplates.filter(item => !item.needs?.builtinOnly) },
    ].filter(section => section.items.length > 0);
  }, [catalogueLoaded, filter, rankedTemplates, sortMode]);
  const shownInOrder = useMemo(() => sections.flatMap(section => section.items), [sections]);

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

  // Enter loads the first card in the current order, like clicking it. Pressed
  // on a search while the list is still loading, it counts once the list is
  // there, unless the text has changed or the focus has left by then.
  const enterWaits = useRef(false);
  const handleSearchKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key !== 'Enter' || event.nativeEvent.isComposing) return;
    if (loading) enterWaits.current = filter.trim() !== '';
    const first = shownInOrder[0];
    if (loading || !first) return;
    event.preventDefault();
    loadTemplate(first.template);
  };
  useEffect(() => {
    if (loading || !enterWaits.current) return;
    enterWaits.current = false;
    if (shownInOrder.length > 0) loadTemplate(shownInOrder[0].template);
  });

  return (
    <Dialog
      title={t('templates.title')}
      onClose={onClose}
      width={980}
      // Centred, so twice the header height off the window keeps the dialog
      // clear of the top bar and the workflow tabs.
      maxHeight="min(86vh, calc(100vh - 160px))"
      className="templates-menu-dialog templates-panel"
    >
      <div className="templates-menu-body">
        {missingTemplate && (
          <div className="template-error" role="alert">{t('templates.notFound', { id: missingTemplate })}</div>
        )}
        <div className="template-toolbar">
          <div className="node-search-wrap template-search-wrap">
            <input
              ref={searchInputRef}
              className="palette-search node-search-input"
              placeholder={t('templates.searchPlaceholder')}
              value={filter}
              onChange={e => { enterWaits.current = false; setFilter(e.target.value); }}
              onBlur={() => { enterWaits.current = false; }}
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
        {!loading && !error && sections.map(section => (
          <section key={section.key} className="template-section" aria-label={section.titleKey ? t(section.titleKey) : undefined}>
            {section.titleKey && <h3 className="template-section-title">{t(section.titleKey)}</h3>}
            <div className="template-grid">
              {section.items.map(({ template, needs }) => (
                <TemplateCard
                  key={template.id}
                  template={template}
                  needs={needs}
                  objectInfo={objectInfo}
                  localUses={localUsageMap[template.id]?.count ?? 0}
                  onLoad={() => loadTemplate(template)}
                />
              ))}
            </div>
          </section>
        ))}
        {!loading && !error && rankedTemplates.length === 0 && (
          <div className="template-empty">{t('templates.noSearchMatches')}</div>
        )}
      </div>
    </Dialog>
  );
}
