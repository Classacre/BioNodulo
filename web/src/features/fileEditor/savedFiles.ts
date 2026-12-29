// Tells the Files panel that the file window saved a file, so that it lists it.
type Listener = (where: 'workspace' | 'cloud') => void;
const listeners = new Set<Listener>();

export function onFileSaved(listener: Listener): () => void {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

export function fileSaved(where: 'workspace' | 'cloud'): void {
  listeners.forEach(listener => listener(where));
}
