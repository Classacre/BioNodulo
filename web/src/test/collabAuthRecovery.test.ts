// web/src/test/collabAuthRecovery.test.ts
import { collabErrorMessage, isAuthRejection, recoverAndReprompt } from '../collab/collabAuthRecovery';
import { ApiError } from '../api/client';

function recorder() {
  const calls: string[] = [];
  return {
    calls,
    deps: {
      clearToken: () => calls.push('clear'),
      setAuthUser: () => calls.push('null'),
      requestCollabAuth: () => calls.push('reprompt'),
    },
  };
}

const joinTarget = { workflowId: 'wf-room', inviteToken: 'invite' };

it('detects 401/403 as auth rejections', () => {
  expect(isAuthRejection(new ApiError('x', 401, 'Unauthorized', null))).toBe(true);
  expect(isAuthRejection(new ApiError('x', 403, 'Forbidden', null))).toBe(true);
  expect(isAuthRejection(new ApiError('x', 500, 'Server', null))).toBe(false);
  expect(isAuthRejection(new Error('net'))).toBe(false);
});

it('clears token and reprompts on auth rejection', () => {
  const { calls, deps } = recorder();
  const handled = recoverAndReprompt(new ApiError('x', 401, 'Unauthorized', null), { ...deps, action: { type: 'create' } });
  expect(handled).toBe(true);
  expect(calls).toEqual(['clear', 'null', 'reprompt']);
});

it('asks a guest to sign in again when the join rejects its token', () => {
  const { calls, deps } = recorder();
  const handled = recoverAndReprompt(new ApiError('x', 401, 'Unauthorized', null), {
    ...deps,
    action: { type: 'join', target: joinTarget },
  });
  expect(handled).toBe(true);
  expect(calls).toEqual(['clear', 'null', 'reprompt']);
});

it('keeps the identity when the host refuses the join', () => {
  // A removed guest must not be offered a fresh identity that the removal does not cover.
  const { calls, deps } = recorder();
  const refused = new ApiError('x', 403, 'Forbidden', { detail: 'The host removed your access to this room' });
  const handled = recoverAndReprompt(refused, { ...deps, action: { type: 'join', target: joinTarget } });
  expect(handled).toBe(false);
  expect(calls).toEqual([]);
  expect(collabErrorMessage(refused)).toBe('The host removed your access to this room');
});

it('falls back to the error text when the server gave no reason', () => {
  expect(collabErrorMessage(new ApiError('HTTP 500 Server (api/x)', 500, 'Server', null))).toBe('HTTP 500 Server (api/x)');
  expect(collabErrorMessage(new ApiError('HTTP 403 Forbidden', 403, 'Forbidden', { detail: '  ' }))).toBe('HTTP 403 Forbidden');
  expect(collabErrorMessage('offline')).toBe('offline');
});
