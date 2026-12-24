import { useEffect, useState } from 'react';
import { useAtom, useAtomValue, useSetAtom } from 'jotai';
import { useTranslation } from 'react-i18next';
import { accountUrlFrom } from '../../utils/accountUrl';
import Icon from '../ui/Icon';
import {
  authUserAtom, cloudAccountAtom, cloudAccountReadyAtom, cloudAskAgainAtom, cloudConfigAtom, cloudCreditsFailedAtom,
  showAuthDialogAtom,
} from '../../state/appAtoms';
import { cloudTrouble, type CloudTrouble } from '../../features/cloudRuns/accountNotices';
import { openModal } from '../../features/modals/modalRegistry';
import type { Me } from '@bionodulo/contract';
import { getCurrentUser } from '../../api/website';
import type { UseClerkAuthResult } from '../../hooks/cloud/useClerkAuth';
import { useDesktopAuth } from '../../hooks/cloud/useDesktopAuth';
import { signOutOAuth } from '../../hooks/cloud/desktopOAuth';
import { isGuestUser, setAuthUser } from '../../auth/authStorage';
import { getUserColor } from '../../auth/userColor';
import '../../i18n/locales/en-surfaces/account';
import '../../i18n/locales/en-surfaces/accountNotices';

interface UserPanelProps {
  onClose: () => void;
  clerkAuth: UseClerkAuthResult;
}

/**
 * Account menu in the editor's left rail. It is the local sign-in entry point
 * AND the signed-in account hub. It deliberately reuses what already exists:
 *   - identity from /api/me; plan and credits from the app's billing poller
 *     (cloudAccountAtom)
 *   - profile edit + session/device management via Clerk's hosted UserProfile
 *   - team members/roles via Clerk's hosted OrganizationProfile
 *   - billing, integrations and files deep-link into the managed cloud dashboard
 * so no bespoke account/session/billing UI is reinvented here.
 */
export default function UserPanel({ onClose, clerkAuth }: UserPanelProps) {
  const { t } = useTranslation();
  const cloudConfig = useAtomValue(cloudConfigAtom);
  const [authUser, showAuthUser] = useAtom(authUserAtom);
  // App owns the auth lifecycle. Mounting another hook here created a second
  // Clerk client and closing the panel removed the app's token refresher.
  const { clerkEnabled, clerkSignedIn, openSignIn, signOut } = clerkAuth;
  const { pending: desktopPending, available: oauthAvailable, signInViaBrowser, cancel: cancelDesktopSignIn } = useDesktopAuth();

  const setShowAuthDialog = useSetAtom(showAuthDialogAtom);
  const configUser = cloudConfig?.user ?? null;
  const guest = isGuestUser(authUser) && !configUser && !clerkSignedIn;

  // Every account action links to the website. Clerk's modal has never worked
  // in either environment: the desktop CSP is `script-src 'self'`, so its UI
  // fetch is blocked and the click silently does nothing, and in the browser
  // the SPA bundles clerk-js without the UI chunks, so `openUserProfile()`
  // throws "Clerk was not loaded with Ui components". The website renders these
  // exact screens properly, which is also how billing, integrations and cloud
  // files already work.
  //
  // The destination is the website of the configuration, else a derived one:
  // the links are there also where the configuration names none.
  const accountUrl = accountUrlFrom(cloudConfig?.accountUrl);
  const accountLinks = {
    account: `${accountUrl}/dashboard/account`,
    team: `${accountUrl}/dashboard/team`,
  };
  const hasCloudAccount = Boolean(configUser) || clerkSignedIn || (Boolean(authUser) && !isGuestUser(authUser));

  // /api/me fills in email + team for a desktop sign-in, whose configuration
  // names no account. It can be asked only once the configuration has said
  // where, and what it said counts for the account it was asked for.
  const desktop = !cloudConfig?.editorMode;
  const accountId = desktop && !guest ? authUser?.id ?? null : null;
  const asks = useAtomValue(cloudAccountReadyAtom) && hasCloudAccount;
  const [askedAgain, askAgain] = useAtom(cloudAskAgainAtom);
  const [answer, setAnswer] = useState<{ accountId: string | null; me: Me | null; trouble: CloudTrouble | null } | null>(null);
  useEffect(() => {
    if (!asks) { setAnswer(null); return; }
    let active = true;
    getCurrentUser().then(
      me => { if (active) setAnswer({ accountId, me, trouble: null }); },
      error => { if (active) setAnswer({ accountId, me: null, trouble: cloudTrouble(error) }); },
    );
    return () => { active = false; };
  }, [asks, accountId, askedAgain]);
  const known = asks && answer?.accountId === accountId ? answer : null;
  const me = known?.me ?? null;

  // An older version could store the account as 'me' when a renewal did not
  // say who it was for; that name also stood in rooms and comments.
  useEffect(() => {
    if (!me?.clerkUserId || authUser?.kind !== 'account' || authUser.id !== 'me') return;
    const id = me.clerkUserId;
    const user = { ...authUser, id, name: me.name || me.email || id, color: getUserColor(id) };
    setAuthUser(user);
    showAuthUser(user);
  }, [me, authUser, showAuthUser]);

  const cloudAccount = useAtomValue(cloudAccountAtom);
  const creditsFailed = useAtomValue(cloudCreditsFailedAtom);
  // Why plan and credits are not shown; the hosted editor's website serves the page itself.
  const trouble = !desktop || !hasCloudAccount || !cloudConfig ? null
    : !cloudConfig.accountUrl ? 'unavailable'
      : known?.trouble ?? (creditsFailed && !cloudAccount ? 'noAnswer' : null);
  const credits = hasCloudAccount && !trouble ? cloudAccount?.credits ?? null : null;

  const name = configUser?.name || me?.name || authUser?.name || null;
  const email = configUser?.email || me?.email || null;
  const teamName = me?.team?.name || cloudConfig?.team?.name || null;
  const plan = hasCloudAccount && !trouble ? cloudAccount?.plan ?? null : null;
  const planLabel = !plan ? '—' : plan === 'free' ? t('account.planFree') : plan.charAt(0).toUpperCase() + plan.slice(1);

  const header = (
    <div className="rail-panel-header">
      <span>{t('account.title')}</span>
      <button className="btn btn-icon" onClick={onClose} title={t('common.close')} aria-label={t('common.close')}>
        <Icon name="close" size={14} />
      </button>
    </div>
  );

  // ---- Signed-out ---------------------------------------------------------
  if (!hasCloudAccount && !guest) {
    return (
      <div className="rail-panel">
        {header}
        <div className="rail-panel-body" style={{ display: 'flex', flexDirection: 'column', gap: 14, padding: 16 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
            <div className="account-avatar account-avatar-empty"><Icon name="user" size={20} /></div>
            <div style={{ minWidth: 0 }}>
              <div style={{ fontWeight: 600 }}>{t('account.signedOutTitle')}</div>
              <div style={{ fontSize: 12, color: 'var(--muted)' }}>{t('account.signedOutHint')}</div>
            </div>
          </div>
          <button className="btn btn-primary" onClick={() => setShowAuthDialog(true)}>
            <Icon name="user" size={14} /> {t('account.setNameAction')}
          </button>
          {clerkEnabled ? (
            <button className="btn btn-primary" onClick={openSignIn}>
              <Icon name="user" size={14} /> {t('account.signIn')}
            </button>
          ) : oauthAvailable ? (
            desktopPending ? (
              <>
                <div style={{ fontSize: 12, color: 'var(--muted)' }}>
                  {t('account.waitingBrowser')}
                </div>
                <button className="btn" onClick={cancelDesktopSignIn}>
                  <Icon name="close" size={14} /> {t('common.cancel')}
                </button>
              </>
            ) : (
              <>
                <button className="btn btn-primary" onClick={signInViaBrowser}>
                  <Icon name="link" size={14} /> {t('account.signInBrowser')}
                </button>
                <div style={{ fontSize: 12, color: 'var(--muted)' }}>
                  {t('account.signInBrowserHint')}
                </div>
              </>
            )
          ) : (
            <div style={{ fontSize: 12, color: 'var(--muted)' }}>
              {t('account.cloudUnavailable')}
            </div>
          )}
        </div>
      </div>
    );
  }

  // ---- Guest --------------------------------------------------------------
  if (guest) {
    return (
      <div className="rail-panel">
        {header}
        <div className="rail-panel-body" style={{ display: 'flex', flexDirection: 'column', gap: 14, padding: 16 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
            <div className="account-avatar">{(authUser?.name || '?').charAt(0).toUpperCase()}</div>
            <div style={{ minWidth: 0 }}>
              <div style={{ fontWeight: 600 }}>{t('account.guestTitle')}</div>
              <div style={{ fontSize: 12, color: 'var(--muted)' }}>{authUser?.name}</div>
            </div>
          </div>
          {clerkEnabled ? (
            <button className="btn btn-primary" onClick={openSignIn}>
              <Icon name="user" size={14} /> {t('account.signIn')}
            </button>
          ) : oauthAvailable ? (
            <button className="btn btn-primary" onClick={signInViaBrowser}>
              <Icon name="link" size={14} /> {t('account.signInBrowser')}
            </button>
          ) : null}
          <button className="btn" onClick={() => setShowAuthDialog(true)}>
            <Icon name="edit" size={14} /> {t('account.changeName')}
          </button>
          <button className="btn account-signout" onClick={() => signOutOAuth()}>
            <Icon name="export" size={14} /> {t('account.signOut')}
          </button>
        </div>
      </div>
    );
  }

  // ---- Signed-in ----------------------------------------------------------
  const initial = (name || email || '?').trim().charAt(0).toUpperCase();
  return (
    <div className="rail-panel">
      {header}
      <div className="rail-panel-body account-body">
        {/* User info */}
        <section className="account-section">
          <div className="account-identity">
            <div className="account-avatar">{initial}</div>
            <div style={{ minWidth: 0 }}>
              <div className="account-name">{name || t('account.signedIn')}</div>
              {email && <div className="account-sub">{email}</div>}
              {teamName && <div className="account-sub">{t('account.team')}: {teamName}</div>}
            </div>
          </div>
        </section>

        {/* Cloud info + plan/credits */}
        <section className="account-section">
          <h4 className="account-heading">{t('account.cloud')}</h4>
          {trouble && (
            <div role="status" style={{ fontSize: 12, color: 'var(--muted)' }}>
              {trouble === 'unavailable' ? t('account.cloudUnavailable')
                : trouble === 'refused' ? t('accountNotices.refused')
                  : trouble === 'noTeam' ? t('accountNotices.noTeam')
                    : `${t('accountNotices.noAnswer')} ${t('accountNotices.noAnswerPlan')}`}
            </div>
          )}
          {trouble === 'noTeam' && (
            <a className="btn btn-sm account-action" href={`${accountUrl}/dashboard`} target="_blank" rel="noopener noreferrer">
              <Icon name="link" size={13} /> {t('accountNotices.openWebsite')}
            </a>
          )}
          {(trouble === 'noTeam' || trouble === 'noAnswer') && (
            <button className="btn btn-sm account-action" onClick={() => askAgain(count => count + 1)}>
              <Icon name="activity" size={13} /> {t('common.retry')}
            </button>
          )}
          <div className="account-row"><span>{t('account.plan')}</span><span className="account-strong">{planLabel}</span></div>
          <div className="account-row"><span>{t('account.credits')}</span><span className="account-strong">{credits ? `${credits.remaining.toLocaleString()} / ${credits.total.toLocaleString()}` : '—'}</span></div>
          {hasCloudAccount && (
            <a className="btn btn-sm account-action" href={accountLinks.account} target="_blank" rel="noopener noreferrer">
              <Icon name="lock" size={13} /> {t('account.sessions')} <Icon name="link" size={11} />
            </a>
          )}
        </section>

        {/* Team */}
        <section className="account-section">
          <h4 className="account-heading">{t('account.teamHeading')}</h4>
          {hasCloudAccount && (
            <a className="btn btn-sm account-action" href={accountLinks.team} target="_blank" rel="noopener noreferrer">
              <Icon name="users" size={13} /> {t('account.manageTeam')} <Icon name="link" size={11} />
            </a>
          )}
          <button className="btn btn-sm account-action" onClick={() => openModal('invite')}>
            <Icon name="users" size={13} /> {t('account.invite')}
          </button>
        </section>

        {/* Billing + integrations + files (managed in the dashboard) */}
        <section className="account-section">
          <h4 className="account-heading">{t('account.manageHeading')}</h4>
          {hasCloudAccount && (
            <>
              <a className="btn btn-sm account-action" href={`${accountUrl}/dashboard/billing`} target="_blank" rel="noopener noreferrer">
                <Icon name="activity" size={13} /> {t('account.billing')} <Icon name="link" size={11} />
              </a>
              <a className="btn btn-sm account-action" href={`${accountUrl}/dashboard/settings`} target="_blank" rel="noopener noreferrer">
                <Icon name="link" size={13} /> {t('account.integrations')} <Icon name="link" size={11} />
              </a>
              <a className="btn btn-sm account-action" href={`${accountUrl}/dashboard/files`} target="_blank" rel="noopener noreferrer">
                <Icon name="folder" size={13} /> {t('account.cloudFiles')} <Icon name="link" size={11} />
              </a>
            </>
          )}
        </section>

        {/* Profile + sign out */}
        <section className="account-section">
          {hasCloudAccount && (
            <a className="btn btn-sm account-action" href={accountLinks.account} target="_blank" rel="noopener noreferrer">
              <Icon name="user" size={13} /> {t('account.editProfile')} <Icon name="link" size={11} />
            </a>
          )}
          <button
            className="btn btn-sm account-action account-signout"
            onClick={() => { if (clerkEnabled) signOut(); else signOutOAuth(); }}
          >
            <Icon name="export" size={13} /> {t('account.signOut')}
          </button>
        </section>
      </div>
    </div>
  );
}
