// The frame around a field that holds a password or a key: what is typed is
// hidden until its button is pressed. A one-line field hides it as a password
// input (its caller sets the type); a box of several lines, which no browser
// hides by itself, does by the style of this frame (styles/ux/node-body.css).
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import Icon from '../ui/Icon';

export default function SecretField({ label, narrow = false, shown, onShow, children }: {
  /** The parameter's label, for the button's name. */
  label: string;
  /** On a node: an eye stands for the button's word, so that the field keeps room for its text. */
  narrow?: boolean;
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
        {narrow ? <Icon name="eye" size={13} /> : action}
      </button>
    </span>
  );
}
