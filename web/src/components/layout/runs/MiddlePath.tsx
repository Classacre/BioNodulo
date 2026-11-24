/** The characters of a long last folder that stay visible whatever the room: a run's short id, the part that tells two runs apart. */
const KEPT_END = 6;

/**
 * A file path on one line, shortened in the middle: the folders at the front
 * give way first, then the middle of the last folder (a run's own), whose end
 * stays. The whole path is the tooltip, and the text itself is whole in the
 * page, so a screen reader and a copy of the selection get the full path.
 */
export default function MiddlePath({ path, className }: { path: string; className?: string }) {
  const cut = Math.max(path.lastIndexOf('/'), path.lastIndexOf('\\'));
  const head = cut > 0 ? path.slice(0, cut) : '';
  const tail = cut > 0 ? path.slice(cut) : path;
  const splitAt = tail.length > 3 * KEPT_END ? tail.length - KEPT_END : tail.length;
  return (
    <span className={className ? `middle-path ${className}` : 'middle-path'} title={path}>
      {head && <span className="middle-path-head">{head}</span>}
      <span className="middle-path-tail">
        <span className="middle-path-tail-start">{tail.slice(0, splitAt)}</span>
        {splitAt < tail.length && <span className="middle-path-tail-end">{tail.slice(splitAt)}</span>}
      </span>
    </span>
  );
}
