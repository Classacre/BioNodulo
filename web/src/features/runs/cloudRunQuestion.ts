// The one question before the desktop app runs a workflow in the cloud: which
// files leave this computer, on which machine the run goes and from when to when
// it is paid for, which passwords go along and which stored keys do not. Asked before the first byte is
// sent. A run that names no file and no stored key of this computer and holds no password is not
// asked about: the press was the answer. And what the message of such a run says
// of where it is found later. Loaded with the first run in the cloud.

import type { RunCompute } from '@bionodulo/contract';
import { getDefaultStore } from 'jotai';
import { createElement } from 'react';
import i18n from '../../i18n';
import '../../i18n/locales/en-surfaces/cloudCharge';
import '../../i18n/locales/en-surfaces/cloudRunQuestion';
import { cloudConfigAtom, computeSpecAtom } from '../../state/appAtoms';
import { confirmDialog } from '../../state/dialogs';
import { runQuestionOpenAtom } from '../../state/runAtoms';
import type { InputSpec, ObjectInfo, Workflow } from '../../types';
import { specCreditsPerHour, specLabel, specToRunBody } from '../../utils/computeSpec';
import { accountUrlFrom } from '../../utils/accountUrl';
import { formatBytes } from '../../utils/formatBytes';
import { openExternal } from '../../utils/links';
import { paramLabel } from '../../utils/paramLabels';
import { redactSecrets } from '../../utils/redaction';
import { getInnerWorkflow } from '../../utils/subgraphView';
import { loadComputeRates } from '../cloudRuns/computeRates';
import { nodeTitleOf } from '../issues/graphChecks';
import type { RunNote } from '../runFeedback/runFeedback';

/** Files, and places of passwords, that are named before the rest is counted. */
const NAMED = 8;

/** A file or a folder of this computer that the run reads. */
export interface LocalInput {
  /** The text the step holds. */
  path: string;
  size: number;
}

const store = getDefaultStore();

type Values = Record<string, unknown>;
const isRecord = (value: unknown): value is Values => Boolean(value) && typeof value === 'object' && !Array.isArray(value);
const REFERENCE = /^\s*\{\{([^{}]*)\}\}\s*$/;
/** The run parameter a value that is nothing but `{{name}}` points at, or null. */
const referencedParameter = (value: unknown): string | null =>
  (typeof value === 'string' ? REFERENCE.exec(value)?.[1].trim() || null : null);

/** `credential://name`: it holds no password, only the name of a key that is stored on this computer. */
export const namesStoredKey = (value: unknown): boolean => typeof value === 'string' && /^\s*credential:\/\//i.test(value);

/** What a subgraph node holds beside values: its steps and its own parameters are read one by one, and its ports hold names. */
const SUBGRAPH_STRUCTURE: ReadonlySet<string> = new Set(['workflow', 'input_ports', 'output_ports']);

/**
 * Where the workflow or the run's parameters hold a password, by the rule that
 * masks them elsewhere (utils/redaction), as "S3 Download: Secret key". Steps
 * that are switched off count: the whole workflow is stored. A subgraph's own
 * workflow may declare parameters too, which an imported one does. `counts` says
 * no to a value that is not to be named although the rule masks it.
 */
export function passwordPlaces(
  workflow: Workflow, parameters: Values, objectInfo: ObjectInfo, counts: (value: unknown) => boolean = () => true,
): string[] {
  const places = new Set<string>();
  const add = (step: string, name: string, spec?: InputSpec) => {
    places.add(i18n.t('cloudRunQuestion.place', { step, field: paramLabel(name, spec) }));
  };
  const read = ({ nodes, parameters: declared }: Partial<Workflow>, around: readonly string[], given: Values) => {
    const declaredHere = Array.isArray(declared) ? declared : [];
    const parameterTitle = around.join(' / ') || i18n.t('parameters.runPromptTitle');
    /** Whether the parameter `name` of this level has a value, so there is one to send. */
    const referenceHasAValue = (name: string): boolean => {
      const parameter = declaredHere.find(entry => entry?.name === name);
      return [given[name], parameter?.value, parameter?.default].some(
        value => value !== undefined && value !== null && value !== '' && counts(value),
      );
    };
    for (const node of nodes ?? []) {
      const meta = objectInfo[node.type] ?? node.node_info ?? null;
      const titles = [...around, nodeTitleOf(node, meta)];
      const inner = node.type === 'subgraph' ? getInnerWorkflow(node) : null;
      // The parameters of a run reach the top level only.
      if (inner) read({ ...inner, parameters: (node.params.workflow as Partial<Workflow>).parameters }, titles, {});
      // An importer may write a node's values under inputs or widgets.
      for (const values of [node.params, (node as unknown as Values).inputs, (node as unknown as Values).widgets]) {
        if (!isRecord(values)) continue;
        const own = Object.fromEntries(Object.entries(values).filter(([name]) => !inner || !SUBGRAPH_STRUCTURE.has(name)));
        const masked = (redactSecrets({ type: node.type, params: own }) as { params: Values }).params;
        for (const [name, value] of Object.entries(own)) {
          if (JSON.stringify(masked[name]) === JSON.stringify(value)) continue;
          const reference = referencedParameter(value);
          if (reference === null) {
            if (counts(value)) add(titles.join(' / '), name, meta?.input_types?.required?.[name] ?? meta?.input_types?.optional?.[name]);
          } else if (referenceHasAValue(reference)) {
            // A field the rule hides that holds nothing but {{name}} carries no
            // password itself: the parameter it names does, whatever its own
            // name sounds like, and it is sent with the workflow all the same.
            add(parameterTitle, reference);
          }
        }
      }
    }
    for (const parameter of declaredHere) {
      if (!parameter?.name) continue;
      const held = [given[parameter.name], parameter.value, parameter.default].filter(counts);
      const masked = held.map(value => redactSecrets(value, parameter.name));
      if (JSON.stringify(masked) !== JSON.stringify(held)) add(parameterTitle, parameter.name);
    }
  };
  read(workflow, [], parameters);
  return [...places];
}

/** The first of a list by name, then how many more. */
export function named(texts: readonly string[]): string {
  const files = texts.slice(0, NAMED).join(', ');
  return texts.length > NAMED ? i18n.t('cloudRunQuestion.andMore', { files, count: texts.length - NAMED }) : files;
}

/** The person's answer; `machine` is the one the question named, which the run then asks for whatever is chosen meanwhile. */
export type CloudRunAnswer = { go: false } | { go: true; machine?: RunCompute };

export async function askBeforeCloudRun(
  workflow: Workflow, parameters: Values, objectInfo: ObjectInfo, files: readonly LocalInput[],
): Promise<CloudRunAnswer> {
  const passwords = passwordPlaces(workflow, parameters, objectInfo, value => !namesStoredKey(value));
  // The keys stored on this computer stay here: a paid run would stop at the first step that needs one.
  const storedKeys = passwordPlaces(workflow, parameters, objectInfo, namesStoredKey);
  if (files.length === 0 && passwords.length === 0 && storedKeys.length === 0) return { go: true };

  const rates = await loadComputeRates();
  const spec = store.get(computeSpecAtom);
  const size = (bytes: number) => formatBytes(bytes, i18n.t, i18n.language);
  const text = [
    ...(files.length > 0 ? [i18n.t('cloudRunQuestion.files', {
      count: files.length,
      files: named(files.map(file => i18n.t('cloudRunQuestion.file', { path: file.path.trim(), size: size(file.size) }))),
      size: size(files.reduce((sum, file) => sum + file.size, 0)),
    })] : []),
    `${i18n.t('cloudRunQuestion.machine', {
      machine: specLabel(spec, rates), each: specCreditsPerHour(spec, rates).toLocaleString(i18n.language),
    })} ${i18n.t('cloudCharge.rule')}`,
    i18n.t(files.length > 0 ? 'cloudRunQuestion.storedWithPaths' : 'cloudRunQuestion.stored'),
    ...(passwords.length > 0
      ? [i18n.t('cloudRunQuestion.password', { count: passwords.length, places: named(passwords) })] : []),
    ...(storedKeys.length > 0
      ? [i18n.t('cloudRunQuestion.storedKey', { count: storedKeys.length, places: named(storedKeys) })] : []),
  ];
  store.set(runQuestionOpenAtom, true);
  try {
    const go = await confirmDialog({
      title: i18n.t('cloudRunQuestion.title', { name: workflow.name || i18n.t('common.untitled') }),
      // A path has no blank to break at. Many long ones scroll by themselves:
      // what is said after them, a password above all, stays in sight.
      message: createElement('div', { style: { overflowWrap: 'anywhere' } },
        ...text.map((line, index) => createElement('p', {
          key: index,
          ...(index === 0 && files.length > 1 ? { tabIndex: 0, style: { margin: 0, maxHeight: '30vh', overflowY: 'auto' } }
            : { style: { margin: index ? '10px 0 0' : 0 } }),
        }, line))),
      confirmLabel: i18n.t(files.length > 0 ? 'cloudRunQuestion.uploadAndRun' : 'cloudRunQuestion.run'),
    });
    return go ? { go, machine: specToRunBody(spec, rates) } : { go };
  } finally {
    store.set(runQuestionOpenAtom, false);
  }
}

/** This app does not list a cloud run again after a restart: its message says where the run is found then, with the way there. */
export function whereTheRunIsFound(): RunNote {
  const url = `${accountUrlFrom(store.get(cloudConfigAtom)?.accountUrl)}/dashboard`;
  return {
    message: i18n.t('cloudRunQuestion.whereFound'),
    actions: [{ label: i18n.t('cloudRunQuestion.openAccount'), onClick: () => openExternal(url) }],
  };
}
