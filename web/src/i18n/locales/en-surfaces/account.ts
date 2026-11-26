// The account strings. Only surfaces that load on first use show them. The
// modules that show them import this file, so the strings arrive in their
// chunk, before they first render.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  account: {
    title: 'Account',
    signedOutTitle: 'Not signed in',
    signedOutHint: 'Sign in to run on the cloud and sync files.',
    signIn: 'Sign in to BioNodulo Cloud',
    signInBrowser: 'Sign in with browser',
    signInBrowserHint: 'Opens BioNodulo Cloud to sign in, then returns here.',
    waitingBrowser: 'Waiting for sign-in in your browser…',
    cloudUnavailable: 'BioNodulo Cloud is not available in this build.',
    signedIn: 'Signed in',
    team: 'Team',
    cloud: 'Cloud',
    plan: 'Plan',
    planFree: 'Free',
    credits: 'Credits',
    sessions: 'Sessions & security',
    teamHeading: 'Team',
    manageTeam: 'Manage team',
    invite: 'Invite collaborator',
    manageHeading: 'Manage',
    billing: 'Billing & usage',
    apiKeys: 'API keys',
    cloudFiles: 'Cloud files',
    editProfile: 'Edit profile',
    signOut: 'Sign out',
    setNameAction: 'Set a display name',
    guestTitle: 'Signed in as guest',
    changeName: 'Change name',
    aiIntegrations: 'AI integrations',
  },
});
