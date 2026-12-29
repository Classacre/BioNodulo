// The body of the question asked before several tabs close: what they have in
// common, then one workflow per line, so a name that holds a comma still reads
// as one name. The caller translates; this only lays the words out. Its
// styles (close-tabs.css) come with the tab strip, so that the stylesheet adds
// no file for the start-up code to know of.
import type { ReactNode } from 'react';

export interface CloseTabsLine {
  name: string;
  /** What is wrong with this one, given only when the lines differ in it. */
  state?: string;
}

export function closeTabsMessage(intro: string, lines: readonly CloseTabsLine[], more?: string): ReactNode {
  return (
    <>
      <p className="close-tabs-intro">{intro}</p>
      <ul className="close-tabs-list">
        {lines.map((line, index) => (
          <li key={index}>
            <span className="close-tabs-name">{line.name}</span>
            {line.state && <span className="close-tabs-state">{' · '}{line.state}</span>}
          </li>
        ))}
        {more && <li className="close-tabs-more">{more}</li>}
      </ul>
    </>
  );
}
