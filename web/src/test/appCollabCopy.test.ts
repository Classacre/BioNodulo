import { describe, expect, it } from 'vitest';

describe('collaboration copy', () => {
  it('returns create, join, and leave collaboration copy from the active locale', async () => {
    const { default: i18n, setLanguage } = await import('../i18n');
    const { makeAppCollabCopy } = await import('../collab/appCollabCopy');

    await setLanguage('es');

    const copy = makeAppCollabCopy(i18n.t);

    expect(copy.createLinkCopiedMessage(true)).toBe('Compartelo con colaboradores mientras esta app se ejecuta.');
    expect(copy.createLinkCopiedMessage(false)).toBe('Este es un enlace local. Inicia un tunel o usa un host publico antes de compartir fuera de esta maquina.');
    expect(copy.createLinkReadyMessage(true)).toBe('Abre Compartir flujo de trabajo para copiarlo.');
    expect(copy.createLinkReadyMessage(false)).toBe('Abre Compartir flujo de trabajo para copiar el enlace local, o inicia BioNodulo mediante un tunel publico.');
    expect(copy.joinPrompt()).toMatchObject({
      title: 'Unirse a colaboracion',
      message: 'Pega un enlace de colaboracion de BioNodulo o ID de sala.',
      inputLabel: 'Enlace compartido',
      placeholder: 'https://bionodulo.example/?workflow=...&invite=...',
      confirmLabel: 'Unirse',
    });
    expect(copy.saveTemplateUnavailableDialog()).toMatchObject({
      title: 'Compartir plantilla no disponible',
      message: 'Inicia colaboracion e inicia sesion para guardar plantillas de flujo de trabajo compartidas.',
    });
    expect(copy.connectedAsRole('editor')).toBe('Conectado como Editor.');
    expect(copy.connectedAsRole('viewer')).toBe('Conectado como Lector.');
    expect(copy.workflowFallback('workflow-1234567890abcdef')).toBe('Flujo de trabajo workflow-123');
    expect(copy.anonymousUserName).toBe('Tu');
    expect(copy.toast.linkCopied).toBe('Enlace de colaboracion copiado');
    expect(copy.toast.linkReady).toBe('Enlace de colaboracion listo');
    expect(copy.toast.joined).toBe('Colaboracion unida');
    expect(copy.toast.stopped).toBe('Colaboracion detenida');
    expect(copy.toast.offlineModeRestored).toBe('Este navegador vuelve al modo sin conexion.');
    expect(copy.toast.templateSaved).toBe('Plantilla guardada');
    expect(copy.error.invalidLinkTitle).toBe('Enlace de colaboracion invalido');
    expect(copy.error.invalidLinkMessage).toBe('Se esperaba una URL de BioNodulo con ?workflow=... o un ID de sala.');
    expect(copy.error.createLinkFailed).toBe('No se pudo crear el enlace de colaboracion');
    expect(copy.error.joinFailed).toBe('No se pudo unir a la colaboracion');
    expect(copy.error.saveTemplateFailed).toBe('No se pudo guardar la plantilla');
  });
});
