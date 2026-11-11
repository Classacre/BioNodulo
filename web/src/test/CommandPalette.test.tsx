import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

describe('CommandPalette', () => {
  beforeEach(() => {
    Element.prototype.scrollIntoView = vi.fn();
  });

  it('renders command palette group headings from locale keys while keeping canonical groups searchable', async () => {
    const { CommandPalette } = await import('../components/ui/CommandPalette');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');

    render(
      <CommandPalette
        open
        onOpenChange={() => undefined}
        items={[
          {
            id: 'palette.clinical',
            label: 'Usar paleta Clinical',
            description: 'Tema clinico de alto contraste para estacion de trabajo.',
            group: 'Appearance',
            groupLabelKey: 'commandPalette.groups.appearance',
            onSelect: () => undefined,
          },
        ]}
      />,
    );

    expect(screen.getByRole('textbox', { name: 'Buscar comandos' })).toHaveAttribute(
      'placeholder',
      'Buscar comandos...',
    );
    expect(screen.getByText('Apariencia')).toBeInTheDocument();
    expect(screen.queryByText('Appearance')).not.toBeInTheDocument();

    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Apariencia' } });

    expect(screen.getByRole('option', { name: /Usar paleta Clinical/ })).toBeInTheDocument();
  });
});
