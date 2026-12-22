import { OMITTED_URL_MARKS } from '@bionodulo/contract';
import { redactSecrets } from '../utils/redaction';
import { redactInlineSecrets } from '../utils/secretText';

const [PARTS_OMITTED, URL_OMITTED] = OMITTED_URL_MARKS;

/** Context contains the draft, never run download URLs or upload responses.
 * A value under a secret's name and a credential inside any other value are masked; an http address keeps only its
 * host and path. */
export function contextDraft(value: unknown): unknown {
  const clean = (item: unknown): unknown => {
    if (typeof item === 'string')
      return item.replace(/https?:\/\/[^\s"'<>]+/g, (text) => {
        try {
          const url = new URL(text);
          const privateParts = Boolean(url.username || url.password || url.search || url.hash);
          url.username = '';
          url.password = '';
          url.search = '';
          url.hash = '';
          return privateParts ? `${url.href} ${PARTS_OMITTED}` : text;
        } catch {
          return URL_OMITTED;
        }
      });
    if (Array.isArray(item)) return item.map(clean);
    if (item && typeof item === 'object')
      return Object.fromEntries(Object.entries(item).map(([key, value]) => [key, clean(value)]));
    return item;
  };
  return clean(redactInlineSecrets(redactSecrets(value)));
}
