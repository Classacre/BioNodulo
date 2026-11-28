import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import Dialog from '../components/ui/Dialog';
import { toast } from '../components/ui';
import { inviteCollaborator } from '../api/website';
import { logError } from '../state/logging';
import '../i18n/locales/en-surfaces/collab';

/**
 * Invite a collaborator to the team by email. The website calls Clerk
 * Organizations, which sends the branded invitation email; on acceptance the
 * invitee joins the team (handled by the website's Clerk webhook). Available in
 * both the cloud editor and the locally-run app when signed into a BioNodulo
 * account (the invite call is bearer/cookie-authed by website.ts).
 */
const InviteDialog: React.FC<{ onClose: () => void }> = ({ onClose }) => {
  const { t } = useTranslation();
  const [email, setEmail] = useState('');
  const [role, setRole] = useState<'member' | 'admin'>('member');
  const [submitting, setSubmitting] = useState(false);

  const close = onClose;

  const submit = async () => {
    const value = email.trim();
    if (!value) return;
    setSubmitting(true);
    try {
      await inviteCollaborator(value, role);
      toast.success(t('collab.inviteSent', { email: value }), {
        message: t('collab.inviteSentMessage', { email: value }),
      });
      close();
    } catch (err) {
      logError('collab.invite', err);
      const msg = err instanceof Error ? err.message : String(err);
      toast.error(t('collab.inviteFailed'), { message: msg });
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Dialog
      title={t('collab.inviteTitle')}
      width={420}
      onClose={close}
      footer={
        <>
          <button className="btn" onClick={close} disabled={submitting}>
            {t('common.cancel')}
          </button>
          <button className="btn btn-primary" onClick={() => void submit()} disabled={submitting || !email.trim()}>
            {submitting ? t('collab.inviteSending') : t('collab.inviteSend')}
          </button>
        </>
      }
    >
      <div className="auth-dialog-form">
        <p className="auth-dialog-text">{t('collab.inviteDescription')}</p>
        <label className="auth-dialog-field">
          {t('collab.inviteEmailLabel')}
          <input
            type="email"
            className="text-input"
            value={email}
            autoFocus
            placeholder="name@example.com"
            onChange={e => setEmail(e.target.value)}
            onKeyDown={e => { if (e.key === 'Enter') void submit(); }}
          />
        </label>
        <label className="auth-dialog-field">
          {t('collab.inviteRoleLabel')}
          <select className="select-input" value={role} onChange={e => setRole(e.target.value as 'member' | 'admin')}>
            <option value="member">{t('collab.inviteRoleMember')}</option>
            <option value="admin">{t('collab.inviteRoleAdmin')}</option>
          </select>
        </label>
      </div>
    </Dialog>
  );
};

export default InviteDialog;
