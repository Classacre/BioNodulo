import { useLayoutEffect, useRef, useState } from 'react';

const ELLIPSIS = '…';

/**
 * `path` in at most `room` characters, cut in one place: the folders at the
 * front give way first, whole ("D:\AI\…\Run_20261124_192624_c9ff95"), and
 * when the last folder alone does not fit, it is cut in its middle, so its
 * start (which workflow) and its end (the part that tells two runs apart)
 * both stay ("Run_20…192624_c9ff95").
 */
export function shortenPath(path: string, room: number): string {
  if (path.length <= room) return path;
  if (room < 2) return ELLIPSIS;
  const lastSeparator = (text: string) => Math.max(text.lastIndexOf('/'), text.lastIndexOf('\\'));
  const cut = lastSeparator(path);
  const tail = cut > 0 ? path.slice(cut) : '';
  if (tail && tail.length + 2 <= room) {
    const front = path.slice(0, room - tail.length - 1);
    // The front ends at a folder's end, not inside a name.
    return `${front.slice(0, lastSeparator(front) + 1) || front}${ELLIPSIS}${tail}`;
  }
  const name = cut >= 0 ? path.slice(cut + 1) : path;
  const keep = room - 1;
  if (name.length <= keep) return `${ELLIPSIS}${name}`;
  const start = Math.floor(keep / 3);
  return `${name.slice(0, start)}${ELLIPSIS}${name.slice(name.length - (keep - start))}`;
}

/**
 * A file path on one line, shortened to the room it has with a single
 * ellipsis (see shortenPath). The path is drawn in a monospace font, so the
 * room is a number of characters. The whole path is the tooltip, and the
 * text itself is whole in the page (it sets the width and is what a screen
 * reader and a copy of the selection get); the shortened text is drawn over
 * it.
 */
export default function MiddlePath({ path, className }: { path: string; className?: string }) {
  const box = useRef<HTMLSpanElement>(null);
  const [room, setRoom] = useState<number | null>(null);
  useLayoutEffect(() => {
    const element = box.current;
    const full = element?.firstElementChild;
    if (!element || !full || typeof ResizeObserver === 'undefined') return undefined;
    const measure = () => {
      const char = path.length > 0 ? full.getBoundingClientRect().width / path.length : 0;
      // A hair of slack, so a width that is a whole number of characters is not one short.
      setRoom(char > 0 ? Math.floor(element.clientWidth / char + 0.01) : null);
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, [path]);
  return (
    <span ref={box} className={className ? `middle-path ${className}` : 'middle-path'} title={path}>
      <span className="middle-path-full">{path}</span>
      <span className="middle-path-shown" aria-hidden="true">{room === null ? path : shortenPath(path, room)}</span>
    </span>
  );
}
