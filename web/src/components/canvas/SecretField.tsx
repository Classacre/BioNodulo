// The frame around a field that holds a password or a key: what is typed is
// hidden until its button is pressed. A one-line field hides it as a password
// input (its caller sets the type); a box of several lines, which no browser
// hides by itself, does by the style of this frame (styles/ux/node-body.css).
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

export default function SecretField({ label, shown, onShow, children }: {
  /** The parameter's label, for the button's name. */
  label: string;
  shown: boolean;
  onShow: (shown: boolean) => void;
  children: ReactNode;
}) {
  const { t } = useTranslation();
  const action = t(shown ? 'canvas.field.hide' : 'canvas.field.show');
  return (
    <span className={`bio-secret-field${shown ? '' : ' is-hidden'}`}>
      {children}
      <button type="button" className="bio-secret-show nodrag nopan" aria-label={`${action} ${label}`} onClick={() => onShow(!shown)}>
        {action}
      </button>
    </span>
  );
}
