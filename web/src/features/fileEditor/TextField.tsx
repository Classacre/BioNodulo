// The text of a file as a field to type in, with the numbers of its lines and
// Tab for indenting. The browser's own field holds the text, so an edit costs
// no more than in any other field; only the numbers in sight are drawn.
import { useCallback, useEffect, useImperativeHandle, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent, type Ref } from 'react';
import { LINE_HEIGHT } from '../fileViewer/RawView';
import { indented } from './edits';

export interface TextFieldHandle {
  /** Puts the caret at a place of the text and brings its line into sight. */
  goTo: (place: number) => void;
}

export interface TextFieldProps {
  name: string;
  /** What Tab does, for a person who cannot see it happen. */
  hint: string;
  text: string;
  wrap: boolean;
  /** What Tab puts in. */
  unit: string;
  faultLine?: number;
  onChange: (value: string) => void;
  onUndo: () => void;
  onRedo: () => void;
  ref: Ref<TextFieldHandle>;
}

/** Wrapped lines have the height the browser gives them, so all of them are laid out a second time to place their numbers. */
const MOST_WRAPPED_LETTERS = 300_000;

export default function TextField({ name, hint, text, wrap, unit, faultLine, onChange, onUndo, onRedo, ref }: TextFieldProps) {
  const field = useRef<HTMLTextAreaElement>(null);
  const numbers = useRef<HTMLDivElement>(null);
  const [place, setPlace] = useState({ top: 0, height: 800, width: 0 });
  const lines = useMemo(() => {
    let count = 1;
    for (let at = text.indexOf('\n'); at >= 0; at = text.indexOf('\n', at + 1)) count += 1;
    return count;
  }, [text]);
  const mirrored = wrap && text.length <= MOST_WRAPPED_LETTERS;
  const digits = wrap && !mirrored ? 0 : Math.max(3, String(lines).length);

  const look = useCallback(() => {
    const element = field.current;
    if (element) setPlace({ top: element.scrollTop, height: element.clientHeight || 800, width: element.clientWidth });
  }, []);
  useLayoutEffect(() => {
    look();
    const observer = new ResizeObserver(look);
    observer.observe(field.current!);
    return () => observer.disconnect();
  }, [look]);

  // The field is written only when it does not hold the text yet: at the
  // start, and after an edit that was not typed in it.
  useLayoutEffect(() => {
    const element = field.current!;
    if (element.value === text) return;
    const { scrollTop, scrollLeft } = element;
    element.value = text;
    element.scrollTop = scrollTop;
    element.scrollLeft = scrollLeft;
  }, [text]);
  // The bar at the edge comes and goes with the text.
  useLayoutEffect(look, [text, wrap, look]);

  const goTo = useCallback((at: number) => {
    const element = field.current;
    if (!element) return;
    element.focus({ preventScroll: true });
    element.setSelectionRange(at, at);
    const line = element.value.slice(0, at).split('\n').length - 1;
    const shown = numbers.current?.querySelector<HTMLElement>(`[data-line="${line + 1}"]`);
    const top = mirrored && shown ? shown.offsetTop : line * LINE_HEIGHT;
    if (wrap && !mirrored) { element.blur(); element.focus(); return; }
    if (top < element.scrollTop || top + LINE_HEIGHT * 2 > element.scrollTop + element.clientHeight) element.scrollTop = Math.max(0, top - element.clientHeight / 2);
    if (!wrap) element.scrollLeft = 0;
  }, [mirrored, wrap]);
  useImperativeHandle(ref, () => ({ goTo }), [goTo]);
  useLayoutEffect(() => { field.current!.setSelectionRange(0, 0); field.current!.focus({ preventScroll: true }); }, []);

  // The menu of the browser undoes by its own list, which knows nothing of the
  // edits made elsewhere. React's onBeforeInput is another event.
  useEffect(() => {
    const element = field.current!;
    const onBeforeInput = (event: InputEvent) => {
      if (event.inputType !== 'historyUndo' && event.inputType !== 'historyRedo') return;
      event.preventDefault();
      if (event.inputType === 'historyUndo') onUndo(); else onRedo();
    };
    element.addEventListener('beforeinput', onBeforeInput);
    return () => element.removeEventListener('beforeinput', onBeforeInput);
  }, [onUndo, onRedo]);

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    const element = event.currentTarget;
    if (event.nativeEvent.isComposing) return;
    const command = event.ctrlKey || event.metaKey;
    const key = event.key.toLowerCase();
    if (command && !event.altKey && (key === 'z' || key === 'y')) {
      event.preventDefault();
      if (key === 'y' || event.shiftKey) onRedo(); else onUndo();
    } else if (event.key === 'Tab' && !command && !event.altKey) {
      event.preventDefault();
      const next = indented({ value: element.value, start: element.selectionStart, end: element.selectionEnd }, unit, event.shiftKey);
      if (next.value === element.value) return;
      const { scrollTop, scrollLeft } = element;
      element.value = next.value;
      element.setSelectionRange(next.start, next.end);
      element.scrollTop = scrollTop;
      element.scrollLeft = scrollLeft;
      onChange(next.value);
    } else if (event.key === 'Escape') {
      // Tab stays in the field, so Escape is the way out of it for the keyboard; once more closes the window.
      event.preventDefault();
      element.closest('.file-editor')?.querySelector<HTMLElement>('button:not(:disabled)')?.focus();
    }
  };

  const first = mirrored || !digits ? 0 : Math.max(0, Math.floor(place.top / LINE_HEIGHT) - 2);
  const last = mirrored ? lines : Math.min(lines, first + Math.ceil(place.height / LINE_HEIGHT) + 4);
  const mirror = mirrored ? text.split('\n') : null;
  const edge = digits ? `calc(${digits + 2}ch + 14px)` : '14px';
  return (
    <div className="file-field">
      <textarea
        ref={field} className="file-field-text" defaultValue={text} aria-label={name} aria-description={hint} data-wrap={wrap || undefined} wrap={wrap ? 'soft' : 'off'}
        spellCheck={false} autoCapitalize="off" autoComplete="off" autoCorrect="off" style={{ paddingLeft: edge }}
        onChange={event => onChange(event.target.value)} onKeyDown={onKeyDown} onScroll={look}
      />
      {digits > 0 && (
        <div className="file-field-numbers" aria-hidden="true" style={mirrored ? { width: place.width || '100%' } : { width: `${digits + 2}ch` }}>
          <div ref={numbers} style={{ transform: `translateY(${(mirrored ? 0 : first * LINE_HEIGHT) - place.top}px)` }}>
            {Array.from({ length: last - first }, (_, at) => (
              <div key={first + at} className="file-field-line" data-line={first + at + 1} data-fault={first + at + 1 === faultLine || undefined} style={{ paddingLeft: edge }}>
                <span style={{ width: `${digits + 2}ch` }}>{first + at + 1}</span>{mirror && (mirror[at] || '\u200b')}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
