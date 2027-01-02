// Who reads a paper, and what that costs. Private AI does it for a team on a
// paid plan, which pays with its credits. A link alone must not spend them, so
// the person is asked before the analysis starts.
import type { Credits } from '@bionodulo/contract';
import { websiteRequest } from '../api/website';
import { confirmDialog } from '../state/dialogs';
import '../i18n/locales/en-surfaces/doiFlow';

/** What a usual paper costs with the first private model: about 14,000 tokens read and 4,000 written. */
const CREDITS_PER_PAPER = 15;
const ANSWER_TIMEOUT_MS = 15_000;

export interface PaperTerms {
  /** Private AI reads the paper, and the person knows it. The website then has nobody else read it. */
  private?: boolean;
  /** What an uploaded PDF costs, for beside the button that sends it; absent when it costs nothing. */
  uploadCost?: string;
}

async function read<T>(path: string): Promise<{ status: number; body: Partial<T> | null }> {
  const answer = await websiteRequest(path, { signal: AbortSignal.timeout(ANSWER_TIMEOUT_MS) });
  return { status: answer.status, body: answer.ok ? await answer.json() as Partial<T> | null : null };
}

/** Asked anew and not taken from what the page knows, which may be minutes old. */
async function whoReads(signedIn: boolean): Promise<'private' | 'free' | 'unknown'> {
  try {
    const { status, body } = await read<Credits>('/billing/credits');
    if (status === 401 && !signedIn) return 'free';
    return body?.assistant ? (body.assistant.private ? 'private' : 'free') : 'unknown';
  } catch {
    return 'unknown';
  }
}

/** Whether the website holds this team's result for the paper and would answer with it, which costs nothing. */
async function isStored(doi: string): Promise<boolean> {
  try {
    const { body } = await read<{ status: string; result: { paper?: { evidenceVersion?: string } } | null }>(
      `/ai/status?doi=${encodeURIComponent(doi)}`,
    );
    // Without the version of its evidence a result is from before, and the paper is read again.
    return body?.status === 'completed' && Boolean(body.result?.paper?.evidenceVersion);
  } catch {
    return false;
  }
}

type Translate = (key: string, opts?: Record<string, unknown>) => string;
type Reader = Awaited<ReturnType<typeof whoReads>>;

/** What holds for a PDF of the person's own, which is read anew each time. */
function uploadTerms(reader: Reader, t: Translate): PaperTerms {
  if (reader === 'free') return {};
  return reader === 'private'
    ? { private: true, uploadCost: t('doiFlow.uploadCost', { credits: CREDITS_PER_PAPER }) }
    : { uploadCost: t('doiFlow.uploadCostUnknown') };
}

const ask = (doi: string, message: string, t: Translate) => confirmDialog({
  title: t('doiFlow.askTitle', { doi }), message, confirmLabel: t('doiFlow.askStart'), cancelLabel: t('doiFlow.askNotNow'),
});

/**
 * For a PDF beside whose button no cost stood: somebody may have signed in, or
 * bought a plan, since the flow began. `agreed` is false when the person was
 * asked and does not want it read now.
 */
export async function agreeToUploadCost(
  doi: string, { signedIn, t }: { signedIn: boolean; t: Translate },
): Promise<PaperTerms & { agreed: boolean }> {
  const terms = uploadTerms(await whoReads(signedIn), t);
  return { ...terms, agreed: !terms.uploadCost || await ask(doi, terms.uploadCost, t) };
}

/** Asks the person where the analysis costs credits, or may. Null: not now. */
export async function agreeToPaperCost(
  doi: string,
  { signedIn, t }: { signedIn: boolean; t: Translate },
): Promise<PaperTerms | null> {
  const reader = await whoReads(signedIn);
  if (reader === 'free') return {};
  const cost = reader === 'private' ? t('doiFlow.cost', { credits: CREDITS_PER_PAPER }) : t('doiFlow.costUnknown');
  const agreed = await isStored(doi) || await ask(doi, `${cost} ${t('doiFlow.costStored')}`, t);
  return agreed ? uploadTerms(reader, t) : null;
}
