/**
 * Wrap a run submission so that a call made while an earlier one is still in
 * flight does nothing (and resolves to undefined). The in-flight state the Run
 * button and the commands read is React state and reaches them one render
 * late, so two key presses in the same frame would otherwise both submit (and
 * a cloud run is billed).
 */
export function oneSubmissionAtATime<A extends unknown[], R = void>(
  inFlight: { current: boolean },
  submit: (...args: A) => Promise<R>,
): (...args: A) => Promise<R | undefined> {
  return async (...args: A) => {
    if (inFlight.current) return undefined;
    inFlight.current = true;
    try {
      return await submit(...args);
    } finally {
      inFlight.current = false;
    }
  };
}
