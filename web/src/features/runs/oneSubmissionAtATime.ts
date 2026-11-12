/**
 * Wrap a run submission so that a call made while an earlier one is still in
 * flight does nothing. The in-flight state the Run button and the commands
 * read is React state and reaches them one render late, so two key presses in
 * the same frame would otherwise both submit (and a cloud run is billed).
 */
export function oneSubmissionAtATime<A extends unknown[]>(
  inFlight: { current: boolean },
  submit: (...args: A) => Promise<void>,
): (...args: A) => Promise<void> {
  return async (...args: A) => {
    if (inFlight.current) return;
    inFlight.current = true;
    try {
      await submit(...args);
    } finally {
      inFlight.current = false;
    }
  };
}
