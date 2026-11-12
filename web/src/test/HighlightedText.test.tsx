import { render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import HighlightedText from '../features/nodeSearch/HighlightedText';

function marked(text: string, ranges: Array<{ start: number; end: number }>) {
  const { container } = render(<HighlightedText className="name" text={text} ranges={ranges} />);
  const element = container.querySelector('.name')!;
  return { element, marks: [...element.querySelectorAll('mark')].map(mark => mark.textContent) };
}

describe('HighlightedText', () => {
  it('marks the ranges and keeps the text of the element exactly the text', () => {
    const { element, marks } = marked('String Operations', [{ start: 0, end: 3 }, { start: 7, end: 9 }]);
    expect(element.textContent).toBe('String Operations');
    expect(marks).toEqual(['Str', 'Op']);
  });

  it('renders plain text without ranges', () => {
    const { element, marks } = marked('FastQC', []);
    expect(element.textContent).toBe('FastQC');
    expect(marks).toEqual([]);
  });

  it('ignores ranges that overlap one already marked or reach past the text', () => {
    const { element, marks } = marked('FastQC', [{ start: 0, end: 4 }, { start: 2, end: 5 }, { start: 5, end: 40 }, { start: 9, end: 12 }]);
    expect(element.textContent).toBe('FastQC');
    expect(marks).toEqual(['Fast', 'Q', 'C']);
  });
});
