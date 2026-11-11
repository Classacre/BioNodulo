import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

describe('CommentPin copy i18n', () => {
  it('renders pluralized comment titles from the active locale', async () => {
    const { default: CommentPin } = await import('../collab/CommentPin');
    const { setLanguage } = await import('../i18n');

    await setLanguage('es');

    render(
      <>
        <CommentPin commentCount={1} hasUnresolved={false} onClick={() => undefined} x={0} y={0} />
        <CommentPin commentCount={2} hasUnresolved onClick={() => undefined} x={20} y={0} />
      </>,
    );

    expect(screen.getByTitle('1 comentario')).toBeInTheDocument();
    expect(screen.getByTitle('2 comentarios (2 sin resolver)')).toBeInTheDocument();
  });
});
