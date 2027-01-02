/**
 * Whether a text is an error of private AI. The website begins each of them so
 * and words it for the person, so it is shown as it is (the assistant's come
 * through PRIVATE_AI_MARK in bionodulo/ai/hosted.py).
 */
export function isPrivateAiError(text: unknown): text is string {
  return typeof text === 'string' && text.startsWith('Private AI:');
}
