import { describe, expect, it } from 'vitest';

describe('collaboration copy', () => {
  it('returns create, join, and leave collaboration copy from the active locale', async () => {
    const { default: i18n, setLanguage } = await import('../i18n');
    const { makeAppCollabCopy } = await import('../collab/appCollabCopy');

    await setLanguage('es');

    const copy = makeAppCollabCopy(i18n.t);

    expect(copy.createLinkCopiedMessage(true)).toBe('Compártelo con colaboradores mientras esta app se ejecuta.');
    expect(copy.createLinkCopiedMessage(false)).toBe('Este es un enlace local. Inicia un túnel o usa un host público antes de compartir fuera de esta máquina.');
    expect(copy.createLinkReadyMessage(true)).toBe('Abre Compartir flujo de trabajo para copiarlo.');
    expect(copy.createLinkReadyMessage(false)).toBe('Abre Compartir flujo de trabajo para copiar el enlace local, o inicia BioNodulo mediante un túnel público.');
    expect(copy.joinPrompt()).toMatchObject({
      title: 'Unirse a colaboración',
      message: 'Pega un enlace de colaboración de BioNodulo o ID de sala.',
      inputLabel: 'Enlace compartido',
      placeholder: 'https://bionodulo.example/?workflow=...&invite=...',
      confirmLabel: 'Unirse',
    });
    expect(copy.connectedAsRole('editor')).toBe('Conectado como Editor.');
    expect(copy.connectedAsRole('viewer')).toBe('Conectado como Lector.');
    expect(copy.workflowFallback('workflow-1234567890abcdef')).toBe('Flujo de trabajo workflow-123');
    expect(copy.anonymousUserName).toBe('Tu');
    expect(copy.toast.linkCopied).toBe('Enlace de colaboración copiado');
    expect(copy.toast.linkReady).toBe('Enlace de colaboración listo');
    expect(copy.toast.joined).toBe('Colaboración unida');
    expect(copy.toast.stopped).toBe('Colaboración detenida');
    expect(copy.toast.offlineModeRestored).toBe('Este navegador vuelve al modo sin conexión.');
    expect(copy.error.invalidLinkTitle).toBe('Enlace de colaboración inválido');
    expect(copy.error.invalidLinkMessage).toBe('Se esperaba una URL de BioNodulo con ?workflow=... o un ID de sala.');
    expect(copy.error.createLinkFailed).toBe('No se pudo crear el enlace de colaboración');
    expect(copy.error.joinFailed).toBe('No se pudo unir a la colaboración');
  });
});
