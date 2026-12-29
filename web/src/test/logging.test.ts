import { describe, it, expect, vi, beforeEach } from 'vitest';
import { logError } from '../state/logging';
import { clearTelemetry, getTelemetryEvents, setTelemetryEnabled } from '../state/telemetry';

describe('state/logging', () => {
  beforeEach(() => {
    setTelemetryEnabled(false);
    clearTelemetry();
    vi.spyOn(console, 'error').mockImplementation(() => {});
  });

  it('always writes the scope and the original error to the console', () => {
    const err = new Error('boom');
    logError('test.scope', err);
    expect(console.error).toHaveBeenCalledWith('[test.scope]', err);
  });

  it('keeps errors out of the telemetry trail while telemetry is off', () => {
    logError('test.scope', new Error('boom'));
    expect(getTelemetryEvents()).toEqual([]);
  });

  it('adds an error event with scope and message once telemetry is on', () => {
    setTelemetryEnabled(true);
    clearTelemetry();
    logError('run.cancel', new Error('boom'));
    logError('test.scope', 'just a string');
    logError('test.scope', { reason: 'shape' });

    const errors = getTelemetryEvents().filter(event => event.event === 'error');
    expect(errors.map(event => event.detail)).toEqual([
      { scope: 'run.cancel', message: 'boom' },
      { scope: 'test.scope', message: 'just a string' },
      { scope: 'test.scope', message: '{"reason":"shape"}' },
    ]);
  });

  it('falls back to String() for values JSON cannot serialise', () => {
    setTelemetryEnabled(true);
    clearTelemetry();
    const circular: Record<string, unknown> = {};
    circular.self = circular;
    logError('test.scope', circular);
    expect(getTelemetryEvents().at(-1)?.detail).toEqual({ scope: 'test.scope', message: '[object Object]' });
  });
});
