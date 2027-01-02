import { beforeEach, describe, expect, it, vi } from 'vitest';
import i18n, { setLanguage } from '../i18n';
import { agreeToPaperCost, agreeToUploadCost } from './paperCost';

const page = vi.hoisted(() => ({ websiteRequest: vi.fn(), confirmDialog: vi.fn() }));
vi.mock('../api/website', () => ({ websiteRequest: page.websiteRequest }));
vi.mock('../state/dialogs', () => ({ confirmDialog: page.confirmDialog }));

const DOI = '10.1186/s13059-014-0550-8';
const PRIVATE = { assistant: { private: true, models: [] } };
const FREE = { assistant: { private: false, models: [] } };
const STORED = { analysisId: 'a', status: 'completed', result: { summary: '', paper: { title: 'T', evidenceVersion: 'paper-evidence-v3' } } };
const COST = 'Private AI reads this paper. That costs about 15 credits of your team.';
const MAY_COST = 'If your team has private AI, it reads this paper, and that may cost credits of your team.';
const READ_BEFORE = 'A paper that was read before costs nothing.';

type Answer = () => Response | Promise<Response>;
const json = (body: unknown, status = 200): Answer => () => new Response(JSON.stringify(body), { status });
const missing = json({ error: 'Analysis not found' }, 404);

function website(credits: Answer, stored: Answer = missing) {
  page.websiteRequest.mockImplementation(async (path: string) => (path === '/billing/credits' ? credits() : stored()));
}
const agree = (signedIn = true) => agreeToPaperCost(DOI, { signedIn, t: i18n.getFixedT(i18n.language) as never });
const question = () => page.confirmDialog.mock.calls[0]?.[0] as { title: string; message: string; confirmLabel: string; cancelLabel: string };

beforeEach(async () => {
  await setLanguage('en');
  page.websiteRequest.mockReset();
  page.confirmDialog.mockReset().mockResolvedValue(true);
});

describe('before a paper is read', () => {
  it('a team with private AI is told what it costs, and its answer counts', async () => {
    website(json(PRIVATE));
    await expect(agree()).resolves.toEqual({ private: true, uploadCost: 'Private AI reads the PDF. That costs about 15 credits of your team.' });
    expect(question()).toEqual({ title: `Analyse ${DOI}?`, message: `${COST} ${READ_BEFORE}`, confirmLabel: 'Start', cancelLabel: 'Not now' });

    page.confirmDialog.mockResolvedValue(false);
    await expect(agree()).resolves.toBeNull();
  });

  it('waits for the answer who reads it', async () => {
    let answer!: (response: Response) => void;
    website(() => new Promise<Response>(resolve => { answer = resolve; }));
    const agreed = agree();
    await Promise.resolve();
    expect(page.confirmDialog).not.toHaveBeenCalled();
    answer(new Response(JSON.stringify(PRIVATE)));
    await agreed;
    expect(page.confirmDialog).toHaveBeenCalledOnce();
  });

  it('a result the website holds is free, so nothing is asked; a PDF would still cost', async () => {
    website(json(PRIVATE), json(STORED));
    await expect(agree()).resolves.toEqual({ private: true, uploadCost: expect.stringContaining('15 credits') });
    expect(page.websiteRequest).toHaveBeenLastCalledWith('/ai/status?doi=10.1186%2Fs13059-014-0550-8', expect.anything());
    expect(page.confirmDialog).not.toHaveBeenCalled();
  });

  it.each([
    ['failed', { status: 'failed', result: null }],
    ['is still running', { status: 'processing', result: null }],
    ['is from before the evidence was kept', { status: 'completed', result: { paper: { title: 'T' } } }],
    ['cannot be read', null],
  ])('a stored analysis that %s does not count as one', async (_what, body) => {
    website(json(PRIVATE), json(body));
    await agree();
    expect(page.confirmDialog).toHaveBeenCalledOnce();
  });

  it.each([['free services read it', json(FREE), true], ['nobody is signed in', json({ error: 'Unauthorized' }, 401), false]])(
    'nothing is asked or said where %s', async (_when, credits, signedIn) => {
      website(credits as Answer);
      await expect(agree(signedIn as boolean)).resolves.toEqual({});
      expect(page.confirmDialog).not.toHaveBeenCalled();
      expect(page.websiteRequest).toHaveBeenCalledOnce();
    });

  it.each([
    ['the website is not reached', () => Promise.reject(new TypeError('Failed to fetch'))],
    ['the website fails', json({ error: 'x' }, 503)],
    ['the person is in no organization', json({ error: 'x' }, 403)],
    ['the sign-in has run out', json({ error: 'x' }, 401)],
    ['the website cannot say who reads it', json({ remaining: 5, plan: 'team' })],
    ['the answer is none', () => new Response('<html>')],
  ] as Array<[string, Answer]>)('it is asked with "may cost" when %s', async (_when, credits) => {
    website(credits);
    await expect(agree()).resolves.toEqual({ uploadCost: 'If your team has private AI, it reads the PDF, and that may cost credits of your team.' });
    expect(question().message).toBe(`${MAY_COST} ${READ_BEFORE}`);
  });

  it('asks in Spanish', async () => {
    await setLanguage('es');
    website(json(PRIVATE));
    await expect(agree()).resolves.toEqual({ private: true, uploadCost: 'La IA privada lee el PDF. Eso cuesta unos 15 créditos de tu equipo.' });
    expect(question()).toEqual({
      title: `¿Analizar ${DOI}?`, confirmLabel: 'Empezar', cancelLabel: 'Ahora no',
      message: 'La IA privada lee este artículo. Eso cuesta unos 15 créditos de tu equipo. Un artículo que ya se leyó no cuesta nada.',
    });
    await setLanguage('en');
  });
});

describe('before a PDF is sent for which no cost was shown', () => {
  const upload = (signedIn = true) => agreeToUploadCost(DOI, { signedIn, t: i18n.getFixedT(i18n.language) as never });
  const UPLOAD = 'Private AI reads the PDF. That costs about 15 credits of your team.';

  it('asks with what it costs, also for a paper the website holds: a PDF is read anew', async () => {
    website(json(PRIVATE), json(STORED));
    await expect(upload()).resolves.toEqual({ private: true, uploadCost: UPLOAD, agreed: true });
    expect(question()).toMatchObject({ title: `Analyse ${DOI}?`, message: UPLOAD });
    page.confirmDialog.mockResolvedValue(false);
    await expect(upload()).resolves.toEqual({ private: true, uploadCost: UPLOAD, agreed: false });
  });

  it('asks nothing where it is still free', async () => {
    website(json({ error: 'Unauthorized' }, 401));
    await expect(upload(false)).resolves.toEqual({ agreed: true });
    website(json(FREE));
    await expect(upload()).resolves.toEqual({ agreed: true });
    expect(page.confirmDialog).not.toHaveBeenCalled();
  });
});
