// The imageLightbox strings. Only surfaces that load on first use show them. The
// modules that show them import this file, so the strings arrive in their
// chunk, before they first render.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  imageLightbox: {
    closeEsc: 'Close (Esc)',
    previous: 'Previous (←)',
    next: 'Next (→)',
    saveImage: 'Save image',
  },
});
