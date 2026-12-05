export class EditorLoadError extends Error {}

// Monaco is ~300 modules, and one failed request fails the whole import. The
// browser then keeps that failure for the life of the document: importing again
// rejects without refetching, even once the server is healthy, so only a page
// reload recovers. Callers tell this apart from a file that could not be read.
export async function loadMonaco() {
  try {
    return (await import('./monaco.js')).default
  } catch (err) {
    throw new EditorLoadError(err.message, { cause: err })
  }
}
