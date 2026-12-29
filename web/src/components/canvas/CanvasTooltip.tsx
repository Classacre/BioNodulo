// One tooltip for the whole canvas. When the pointer rests for half a second
// on a port, a node's title or a parameter, it says what that is: a port's
// label as the node shows it (whole, where the node cuts it), its type in
// words on the type's colour, and its description; a node's tool, what
// it does and what it needs; a parameter's label, its raw name, description,
// default and range, and where the links set it from. An input that keeps
// several links says so, and how many it has. It listens to one
// pointermove on the canvas host and keeps one timer, and finds what is under
// the pointer only when the pointer rests, through the attributes the canvas
// puts there (data-port, data-node-title, data-widget). It stays away while
// anything is dragged or typed and when "Show tooltips" is off.
import '../../styles/ux/ports.css';
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode, type RefObject } from 'react';
import { useReactFlow, type Edge as RFEdge, type Node as RFNode } from '@xyflow/react';
import type { TFunction } from 'i18next';
import { useTranslation } from 'react-i18next';
import { linuxOnlyTextOf, missingToolsOf } from '../../features/issues/issuesStore';
import { getSetting } from '../../settings/store';
import type { InputSpec, NodeMetadata } from '../../types';
import { gathersLinks } from '../../utils/inputLinks';
import { choiceText } from '../../utils/nodeLayout';
import { paramLabel } from '../../utils/paramLabels';
import { textColorOn, typeColor } from '../../utils/typeColors';
import { TooltipBubble } from '../ui/Tooltip';
import type { GraphNode } from './canvasModel';
import { portLabel } from './portLabels';

/** How long the pointer rests before the tooltip shows. */
export const TOOLTIP_IDLE_MS = 500;
// A port row (its label too) says what its port is.
const TARGETS = '[data-port], .bio-node-port, [data-node-title], [data-widget]';
// A long description is cut to its first line, and that to this many characters.
const DESCRIPTION_CHARS = 180;

/** What the tooltip reads the canvas through. */
export interface CanvasLookup {
  node: (id: string) => RFNode | undefined;
  edges: () => readonly RFEdge[];
}

function specOf(meta: NodeMetadata | null | undefined, key: string): InputSpec | undefined {
  return meta?.input_types?.required?.[key] ?? meta?.input_types?.optional?.[key] ?? meta?.input_types?.hidden?.[key];
}

function firstLine(text: string | undefined): string | undefined {
  const line = text?.trim().split('\n')[0].trim();
  if (!line) return undefined;
  return line.length > DESCRIPTION_CHARS ? `${line.slice(0, DESCRIPTION_CHARS - 1).trimEnd()}…` : line;
}

function shown(value: unknown, spec: InputSpec | undefined): string | undefined {
  if (value === undefined || value === null || value === '') return undefined;
  return typeof value === 'object' ? JSON.stringify(value) : choiceText(spec, value);
}

/** A data type as people say it: the plain ones in words, a format by its name ("FASTQ list"). */
export function typeInWords(type: string, t: TFunction): string {
  switch (type.toUpperCase()) {
    case '': case '*': case 'ANY': return t('canvas.tooltip.anyType');
    case 'STRING': return t('canvas.tooltip.typeText');
    case 'INT': return t('canvas.tooltip.typeWholeNumber');
    case 'FLOAT': return t('canvas.tooltip.typeNumber');
    case 'BOOLEAN': return t('canvas.tooltip.typeYesNo');
    case 'FILE': return t('canvas.tooltip.typeFile');
    case 'DIRECTORY': return t('canvas.tooltip.typeFolder');
    default: return paramLabel(type);
  }
}

function TypeBadge({ type, t }: { type: string; t: TFunction }) {
  const background = typeColor(type);
  return <span className="canvas-tip-type" style={{ background, color: textColorOn(background) }}>{typeInWords(type, t)}</span>;
}

/** Why the node has the outline of missing tools, naming the tools when the dependency report does, or why this Mac cannot run it. */
function MissingTools({ nodeId, t }: { nodeId: string; t: TFunction }) {
  const linuxOnly = linuxOnlyTextOf(nodeId);
  if (linuxOnly) return <div className="canvas-tip-warning">{t(linuxOnly.key, linuxOnly.values)}</div>;
  const tools = missingToolsOf(nodeId);
  return (
    <div className="canvas-tip-warning">
      {tools.length > 0 ? t('canvas.tooltip.notInstalledTools', { tools: tools.join(', ') }) : t('canvas.tooltip.notInstalled')}
    </div>
  );
}

/** The links into an input of a node, as the canvas draws them. */
function linksInto(lookup: CanvasLookup, nodeId: string | undefined, input: string): RFEdge[] {
  return lookup.edges().filter(edge => edge.target === nodeId && edge.targetHandle === input);
}

function nodeTitle(node: RFNode | undefined, fallback: string): string {
  return (node?.data as { g?: GraphNode } | undefined)?.g?.title ?? fallback;
}

/** The tooltip of a port, a node title or a parameter, or null when there is nothing to say. */
export function describeCanvasTarget(element: HTMLElement, lookup: CanvasLookup, t: TFunction): ReactNode {
  const nodeId = element.closest<HTMLElement>('.react-flow__node')?.dataset.id;
  const node = nodeId ? lookup.node(nodeId) : undefined;
  const data = node?.data as { g?: GraphNode; missingDependency?: boolean } | undefined;
  const g = data?.g;

  // A port row speaks for its dot; a parameter row, which holds a connection
  // point too, speaks for the parameter.
  const handle = element.dataset.port !== undefined ? element
    : element.classList.contains('bio-node-port') ? element.querySelector<HTMLElement>(':scope > [data-port]') : null;
  const port = handle?.dataset.port;
  if (port !== undefined) {
    const separator = port.indexOf(':');
    const name = port.slice(separator + 1);
    const input = port.startsWith('in:');
    const spec = input ? specOf(g?.meta, name) : undefined;
    const description = firstLine(spec?.description || spec?.tooltip);
    const label = g ? portLabel(g, name, input ? 'in' : 'out') : name;
    const links = handle?.dataset.gathers !== undefined ? linksInto(lookup, nodeId, name).length : undefined;
    return (
      <div className="canvas-tip">
        <div className="canvas-tip-head"><span>{label}</span><TypeBadge type={handle?.dataset.type ?? ''} t={t} /></div>
        {description && <div className="canvas-tip-line">{description}</div>}
        {links !== undefined && (
          <div className="canvas-tip-meta">
            {links > 1 ? t('canvas.tooltip.severalLinks', { count: links }) : t('canvas.tooltip.takesSeveral')}
          </div>
        )}
      </div>
    );
  }

  if (!g) return null;
  if (element.dataset.nodeTitle !== undefined) {
    const meta = g.meta;
    const tools = meta?.requires_external_tools ?? [];
    const description = firstLine(meta?.description);
    return (
      <div className="canvas-tip">
        <div className="canvas-tip-head">{g.title}</div>
        {meta?.display_name && meta.display_name !== g.title && <div className="canvas-tip-meta">{meta.display_name}</div>}
        {description && <div className="canvas-tip-line">{description}</div>}
        {tools.length > 0 && <div className="canvas-tip-meta">{t('canvas.tooltip.needs', { tools: tools.join(', ') })}</div>}
        {data?.missingDependency && <MissingTools nodeId={g.id} t={t} />}
      </div>
    );
  }

  const key = element.dataset.widget;
  if (key === undefined || !nodeId) return null;
  const spec = specOf(g.meta, key);
  // The label as the node shows it, whole, which a narrow node may cut short.
  const label = paramLabel(key, spec);
  const description = firstLine(spec?.description || spec?.tooltip);
  const fallback = spec?.password ? undefined : shown(spec?.default, spec);
  const range = spec?.min !== undefined && spec?.max !== undefined ? t('canvas.tooltip.range', { min: spec.min, max: spec.max })
    : spec?.min !== undefined ? t('canvas.tooltip.atLeast', { min: spec.min })
    : spec?.max !== undefined ? t('canvas.tooltip.atMost', { max: spec.max })
    : undefined;
  const found = g.linkedParams.includes(key) ? linksInto(lookup, nodeId, key) : [];
  const links = gathersLinks(spec) ? found : found.slice(0, 1);
  return (
    <div className="canvas-tip">
      <div className="canvas-tip-head">
        {/* The raw name, for a parameter whose label is not the name itself. */}
        {label !== key ? <><span>{label}</span><span className="canvas-tip-key">{key}</span></> : <span className="canvas-tip-key">{key}</span>}
      </div>
      {description && <div className="canvas-tip-line">{description}</div>}
      {fallback !== undefined && <div className="canvas-tip-meta">{t('canvas.tooltip.defaultValue', { value: fallback })}</div>}
      {range && <div className="canvas-tip-meta">{range}</div>}
      {links.map(link => (
        <div className="canvas-tip-meta" key={link.id}>
          {t('canvas.tooltip.linkedFrom', { node: nodeTitle(lookup.node(link.source), link.source), output: link.sourceHandle ?? '' })}
        </div>
      ))}
    </div>
  );
}

/**
 * Where a tooltip of `size` goes for `anchor`: centred above it, or below it
 * when there is no room above, and moved inside the window, 8 px from its edges.
 */
export function placeTooltip(
  anchor: { left: number; top: number; width: number; height: number },
  size: { width: number; height: number },
  viewport: { width: number; height: number },
): { left: number; top: number } {
  const gap = 8;
  const margin = 8;
  let top = anchor.top - gap - size.height;
  if (top < margin) top = anchor.top + anchor.height + gap;
  top = Math.max(margin, Math.min(top, viewport.height - margin - size.height));
  const centred = anchor.left + anchor.width / 2 - size.width / 2;
  const left = Math.max(margin, Math.min(centred, viewport.width - margin - size.width));
  return { left, top };
}

interface Tip {
  target: HTMLElement;
  content: ReactNode;
}

export default function CanvasTooltip({ hostRef }: { hostRef: RefObject<HTMLElement | null> }) {
  const { t } = useTranslation();
  const rf = useReactFlow();
  const [tip, setTip] = useState<Tip | null>(null);
  const [position, setPosition] = useState<{ left: number; top: number } | null>(null);
  const bubbleRef = useRef<HTMLDivElement>(null);
  const tipRef = useRef(tip);
  tipRef.current = tip;
  const tRef = useRef(t);
  tRef.current = t;

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;
    const lookup: CanvasLookup = { node: id => rf.getNode(id), edges: () => rf.getEdges() };
    let timer: number | undefined;
    const wait = () => {
      if (timer !== undefined) window.clearTimeout(timer);
      timer = undefined;
    };
    const hide = () => {
      wait();
      if (tipRef.current) setTip(null);
    };
    // A link or a node is being dragged.
    const dragging = (event: PointerEvent) => event.buttons !== 0 || host.dataset.dragDir !== undefined;
    const onMove = (event: PointerEvent) => {
      wait();
      const hit = event.target instanceof Element ? event.target.closest<HTMLElement>(TARGETS) : null;
      // A port's dot and its label are one target: moving between them keeps the tooltip.
      const target = hit?.closest<HTMLElement>('.bio-node-port') ?? hit;
      const current = tipRef.current;
      if (current && current.target !== target) setTip(null);
      if (!target || !host.contains(target) || dragging(event) || current?.target === target) return;
      timer = window.setTimeout(() => {
        timer = undefined;
        if (!target.isConnected || host.dataset.dragDir !== undefined || !getSetting('bionodulo.tooltipsEnabled')) return;
        const content = describeCanvasTarget(target, lookup, tRef.current);
        if (content) setTip({ target, content });
      }, TOOLTIP_IDLE_MS);
    };
    host.addEventListener('pointermove', onMove);
    host.addEventListener('pointerdown', hide);
    host.addEventListener('pointerleave', hide);
    host.addEventListener('wheel', hide, { passive: true });
    // Any key: the user is typing (or acting), and the tooltip would be in the way.
    window.addEventListener('keydown', hide, true);
    return () => {
      wait();
      host.removeEventListener('pointermove', onMove);
      host.removeEventListener('pointerdown', hide);
      host.removeEventListener('pointerleave', hide);
      host.removeEventListener('wheel', hide);
      window.removeEventListener('keydown', hide, true);
    };
  }, [hostRef, rf]);

  // Measured once it is drawn (hidden), then placed beside what it describes.
  useLayoutEffect(() => {
    setPosition(null);
    if (!tip) return;
    const bubble = bubbleRef.current?.getBoundingClientRect();
    if (!bubble) return;
    setPosition(placeTooltip(tip.target.getBoundingClientRect(), bubble, { width: window.innerWidth, height: window.innerHeight }));
  }, [tip]);

  if (!tip) return null;
  return (
    <TooltipBubble ref={bubbleRef} style={position ?? { left: 0, top: 0, visibility: 'hidden' }}>
      {tip.content}
    </TooltipBubble>
  );
}
