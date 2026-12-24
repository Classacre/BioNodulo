// What is said about the cloud account of the desktop app when the website
// cannot be asked for it. Only surfaces that load on first use say it (the
// Account and the Files panel, and the message that a sign-in has ended). They
// import this file, so the strings arrive in their chunk, before they first
// render.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  accountNotices: {
    signedOutTitle: 'You were signed out of BioNodulo Cloud',
    signedOutText: 'The sign-in is no longer valid. Your workflows and files on this computer are not affected. Sign in again in the Account panel.',
    openAccount: 'Open Account',
    noAnswer: 'BioNodulo Cloud does not answer.',
    noAnswerPlan: 'Your plan and credits show here when it does.',
    refused: 'BioNodulo Cloud does not accept this sign-in. Sign out and sign in again.',
    noTeam: 'This account has no team yet. Create one on the website, then try again.',
    openWebsite: 'Open the website',
  },
});
