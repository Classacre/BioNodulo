// Sentences a person acts on, held against what the code does today, in every
// language of the editor. Each says a few things that must not be left out.
import { afterAll, describe, expect, it } from 'vitest';
import '../i18n/locales/en-surfaces/aiWorkflow';
import '../i18n/locales/en-surfaces/cloudRunQuestion';
import '../i18n/locales/en-surfaces/exportModal';
import '../i18n/locales/en-surfaces/runsDrawer';
import '../i18n/locales/en-surfaces/settings';
import i18n, { setLanguage, supportedLanguages } from '../i18n';

type Said = Record<string, { says: RegExp[]; never?: RegExp }>;

const SENTENCES: Record<string, Said> = {
  en: {
    // Everything bionodulo/ai/tools.py and skills.py ask code_tools_allowed for.
    'settings.ai.allowCodeToolsDescription': {
      says: [/without asking/, /start and repeat runs/, /download data from any public address/, /custom nodes/, /skill folders/, /feynman/],
    },
    // Only nodes/declarative_cwl.py and the two other CWL runtimes read it.
    'settings.execution.timeoutSecondsDescription': { says: [/CWL/, /Other steps do not/] },
    // Write File, S3 Download: inside the step's folder (core/paths.py step_path).
    'aiWorkflow.runProposal.kind.writes_file': { says: [/folder of the step/], never: /where the workflow says/ },
    // Memoize, Cache Control: a plain name inside the app's cache folder.
    'aiWorkflow.runProposal.kind.store': { says: [/cache folder of the app/], never: /workflow names/ },
    // The website's dashboard lists no runs; the cloud editor does.
    'runsDrawer.older.goneCloud': { says: [/cloud editor/, /History panel/], never: /on the website, under/ },
    'runsDrawer.older.goneUnknown': { says: [/cloud editor/, /History panel/], never: /on the website, under/ },
    // Its button opens the dashboard, which has the way to the cloud editor.
    'cloudRunQuestion.whereFound': { says: [/cloud editor/, /from your cloud account/, /History panel/], never: /run in your cloud account/ },
    // downloadExport puts the workflow into the picture as withoutPasswords gives it.
    'exportModal.formatHelp.image': { says: [/whole workflow/, /Passwords and keys are left out/, /asked for them again/], never: /are in the file/ },
  },
  es: {
    'settings.ai.allowCodeToolsDescription': {
      says: [/sin preguntarte/, /iniciar y repetir ejecuciones/, /cualquier dirección pública/, /nodos personalizados/, /carpetas de habilidades/, /feynman/],
    },
    'settings.execution.timeoutSecondsDescription': { says: [/CWL/, /Los demás pasos no/] },
    'aiWorkflow.runProposal.kind.writes_file': { says: [/carpeta del paso/], never: /donde indica/ },
    'aiWorkflow.runProposal.kind.store': { says: [/carpeta de caché de la aplicación/], never: /indica el flujo/ },
    'runsDrawer.older.goneCloud': { says: [/editor en la nube/, /panel Historial/], never: /en el sitio web, en/ },
    'runsDrawer.older.goneUnknown': { says: [/editor en la nube/, /panel Historial/], never: /en el sitio web, en/ },
    'cloudRunQuestion.whereFound': { says: [/editor en la nube/, /desde tu cuenta en la nube/, /panel Historial/], never: /ejecución en tu cuenta/ },
    'exportModal.formatHelp.image': { says: [/flujo completo/, /contraseñas y claves se omiten/, /se piden otra vez/], never: /están en el archivo/ },
  },
};

afterAll(() => setLanguage('en'));

it('covers every language the editor has', () => {
  expect(Object.keys(SENTENCES).sort()).toEqual(supportedLanguages.map(({ code }) => code).sort());
});

describe.each(Object.keys(SENTENCES))('in %s', language => {
  it.each(Object.entries(SENTENCES[language]))('%s is complete and true', async (key, { says, never }) => {
    await setLanguage(language as 'en' | 'es');
    expect(i18n.exists(key)).toBe(true);
    const text = i18n.t(key);
    for (const part of says) expect(text).toMatch(part);
    if (never) expect(text).not.toMatch(never);
  });
});
