// The links into the inputs of a node that gather values, in the order the
// run uses them: one list per input that has two links or more, each link
// with buttons to move it up or down and to remove it. An input for one value
// has nothing to order and no list. Inside a subgraph the values that come in
// through the Subgraph inputs panel stand first, in the order of its ports:
// they are ports of the subgraph node, changed there, and have no buttons.
import { useLayoutEffect, useRef, type MouseEvent } from 'react';
import { useTranslation } from 'react-i18next';
import Icon from '../../components/ui/Icon';
import type { NodeMetadata, ObjectInfo, WorkflowEdge, WorkflowNode } from '../../types';
import { inputGathers } from '../../utils/inputLinks';
import { paramLabel } from '../../utils/paramLabels';
import { isIOPanelNode } from '../../utils/subgraphView';
import { nodeTitle } from './WorkflowOutline';
import '../../i18n/locales/en-surfaces/inspector';

export interface InputLinksProps {
  node: WorkflowNode;
  meta: NodeMetadata | null;
  /** The nodes and links of the level the node is on. */
  nodes: readonly WorkflowNode[];
  edges: readonly WorkflowEdge[];
  objectInfo: ObjectInfo;
  /** Gives the links of one input this order. */
  onOrder(linkIds: string[]): void;
  onRemove(linkId: string): void;
}

interface Row {
  id: string;
  source: string;
  output: string;
  /** The link comes from the subgraph's inputs panel. */
  fromPanel: boolean;
}

type Action = 'up' | 'down' | 'remove';

/** The inputs of a node with several links they keep, each with its links in the order of the run. */
function gatheredLinks({ node, meta, edges }: InputLinksProps): Map<string, WorkflowEdge[]> {
  const byInput = new Map<string, WorkflowEdge[]>();
  for (const edge of edges) {
    if (edge.to.node !== node.id || !inputGathers(node, meta, edge.to.input)) continue;
    byInput.set(edge.to.input, [...byInput.get(edge.to.input) ?? [], edge]);
  }
  for (const [input, links] of byInput) if (links.length < 2) byInput.delete(input);
  return byInput;
}

export default function InputLinks(props: InputLinksProps) {
  const { meta, nodes, objectInfo, onOrder, onRemove } = props;
  const { t } = useTranslation();
  // The button the keyboard goes on from once the list shows what it did: a
  // row that moves takes its button along, and a row that went has none.
  const pressed = useRef<{ link: string; action: Action; at: number; input: string; panel: Element | null } | null>(null);
  const byInput = gatheredLinks(props);
  const rowsOf = (links: readonly WorkflowEdge[]): Row[] => {
    const rows = links.map(({ id, from }): Row => {
      const source = nodes.find(other => other.id === from.node);
      return source && isIOPanelNode(source)
        ? { id, source: t('canvas.subgraphInputsTitle'), output: from.output, fromPanel: true }
        : { id, source: source ? nodeTitle(source, objectInfo) : from.node, output: paramLabel(from.output), fromPanel: false };
    });
    return [...rows.filter(row => row.fromPanel), ...rows.filter(row => !row.fromPanel)];
  };
  const order = [...byInput].map(([input, links]) => `${input}\n${links.map(link => link.id).join('\n')}`).join('\n\n');

  useLayoutEffect(() => {
    const from = pressed.current;
    pressed.current = null;
    if (!from?.panel?.isConnected) return;
    // Only a focus that went with the button, never one the person has moved since.
    const active = document.activeElement;
    if (active && active !== document.body && !active.closest('.inspector-gathered')) return;
    const buttons = Array.from(from.panel.querySelectorAll<HTMLButtonElement>('.inspector-gathered button'))
      .filter(button => !button.disabled && button.dataset.input === from.input);
    const removes = buttons.filter(button => button.dataset.action === 'remove');
    const ofRow = from.action === 'remove'
      ? removes[from.at] ?? removes[removes.length - 1]
      : buttons.find(button => button.dataset.link === from.link && button.dataset.action === from.action)
        ?? buttons.find(button => button.dataset.link === from.link && button.dataset.action !== 'remove');
    const target = ofRow ?? from.panel.querySelector<HTMLElement>('[data-inspector-focus]')
      ?? from.panel.querySelector<HTMLElement>('[role="tab"][aria-selected="true"]');
    target?.focus();
  }, [order]);

  if (byInput.size === 0) return null;
  return (
    <div className="inspector-gathered">
      {[...byInput].map(([input, links]) => {
        const rows = rowsOf(links);
        const movable = rows.filter(row => !row.fromPanel);
        const label = paramLabel(input, meta?.input_types?.required?.[input] ?? meta?.input_types?.optional?.[input]);
        const button = (row: Row, action: Action, icon: string, name: string, act: () => void, disabled = false) => (
          <button
            type="button"
            className="inspector-link-button"
            data-link={row.id}
            data-input={input}
            data-action={action}
            aria-label={name}
            title={name}
            disabled={disabled}
            onClick={(event: MouseEvent<HTMLButtonElement>) => {
              pressed.current = {
                link: row.id, action, at: movable.indexOf(row), input, panel: event.currentTarget.closest('.inspector'),
              };
              act();
            }}
          >
            <Icon name={icon} size={13} />
          </button>
        );
        const move = (row: Row, by: 1 | -1) => () => {
          const ids = movable.map(other => other.id);
          const at = ids.indexOf(row.id);
          [ids[at], ids[at + by]] = [ids[at + by], ids[at]];
          onOrder(ids);
        };
        const title = t('inspector.links.into', { input: label });
        return (
          <section key={input} className="inspector-gathered-input" aria-label={title}>
            <h3 className="inspector-block-title">{title}</h3>
            <ol>
              {rows.map((row, index) => (
                <li key={row.id}>
                  <span className="inspector-link-place" aria-hidden="true">{index + 1}</span>
                  <span className="inspector-link-from">
                    <span className="inspector-link-source">{row.source}</span>
                    <span className="inspector-link-output">{row.output}</span>
                  </span>
                  {!row.fromPanel && (
                    <span className="inspector-link-buttons">
                      {button(row, 'up', 'chevronUp', t('inspector.links.moveUp', { node: row.source }), move(row, -1), row === movable[0])}
                      {button(row, 'down', 'chevronDown', t('inspector.links.moveDown', { node: row.source }), move(row, 1), row === movable[movable.length - 1])}
                      {button(row, 'remove', 'close', t('inspector.links.remove', { node: row.source }), () => onRemove(row.id))}
                    </span>
                  )}
                </li>
              ))}
            </ol>
          </section>
        );
      })}
    </div>
  );
}
