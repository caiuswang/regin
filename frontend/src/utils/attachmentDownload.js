// Saving an attachment to disk.
//
// The bytes endpoint is authenticated and a plain `<a href download>` cannot
// attach the Authorization header, so a saved attachment is pulled through
// the api client into an object URL first; a held one already has its bytes
// in the browser.
import api from '../api'

function save(url, filename) {
  const a = document.createElement('a')
  a.href = url
  a.download = filename || ''
  a.rel = 'noopener'
  document.body.appendChild(a)
  a.click()
  a.remove()
}

/** `item` is `{ file?, url?, path?, filename }`: held bytes, a local object URL, or an api path. */
export async function downloadAttachment(item) {
  if (item?.file) {
    const url = URL.createObjectURL(item.file)
    save(url, item.filename)
    URL.revokeObjectURL(url)
    return
  }
  if (item?.url && !item.path) {
    save(item.url, item.filename)
    return
  }
  if (!item?.path) return
  const url = await api.getBlobUrl(item.path)
  save(url, item.filename)
  URL.revokeObjectURL(url)
}
