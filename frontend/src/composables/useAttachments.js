// Attachments hung off a saved row — a task, a feature, or a defect.
// `resource` is the api segment (`tasks` | `features` | `defects`);
// everything else is identical, because all three serve
// `{id, attachments:[AttachmentSummary]}` and the same three routes under it.
//
// The surfaces differ in exactly one way, and it is the reason this is not
// `useImagePaste`: a capture composer has no row id yet. Bytes pasted there
// are HELD in the browser and uploaded by `flush(id)` once the row exists, so
// nothing is staged server-side for an idea that is abandoned mid-typing and
// there is no orphan to sweep. An edit sheet binds a saved row and every
// gesture is an immediate write, because there the row is already there to
// hang the bytes off.
//
// An entry is `{ key, idx, kind, filename, mediaType, byteSize, url, path,
// name, pending, file }`. `url` is an object URL for a picture (a held file
// already has its bytes in the browser; a saved picture is pulled through the
// authenticated api client because an `<img>` cannot attach the Authorization
// header itself) and empty for a saved non-image, whose bytes are fetched only
// when somebody downloads it. `path` is the api path of a saved attachment.
//
// A HELD entry carries an `idx` too, and that is what lets a composer write
// the reference into the body at the moment of the paste rather than after
// the row exists. The index is allocated here, monotonically and never
// reissued — remove the first of two held files and the second keeps the
// index its reference already names — and `flush` asks the server for it. The
// server honours a free index, and for a row minted seconds ago every index
// is free.
import { onUnmounted, ref } from 'vue'
import api from '../api'
import { attachmentFilesFrom, guessKind, toBase64 } from '../utils/attachmentFiles'
import { formatter } from '../i18n/active.js'

export function useAttachments(resource = 'tasks') {
  const items = ref([])
  const busy = ref(false)
  const error = ref('')

  let ownerId = null
  let seq = 0
  // High-water mark for the indices this composable hands to held files.
  // Monotonic, so a removal never renumbers an index some prose already cites.
  let heldIdx = 0
  // Bumped by every `bind`, so an adopt still in flight when the sheet is
  // rebound (or torn down) drops its URL instead of repopulating a list that
  // now belongs to a different row.
  let generation = 0

  function reset() {
    for (const item of items.value) if (item.url) URL.revokeObjectURL(item.url)
    items.value = []
    heldIdx = 0
    error.value = ''
    // The owner goes with the list, and that is the whole point. `flush` binds
    // this instance to the row it just created, and a composer is mounted for
    // the life of the page: leave the id behind and the NEXT thing pasted into
    // the same composer is written straight onto the row before it — a second
    // bug report's screenshot filed as evidence for the first.
    ownerId = null
  }

  const pathOf = (idx) => `/${resource}/${ownerId}/attachments/${idx}`

  function defaultName(idx) {
    return idx
      ? formatter().t('pipeline.use_attached_images.image_n', { idx })
      : formatter().t('pipeline.use_attached_images.pasted_image')
  }

  function entry({ idx = null, kind = 'image', filename = '', mediaType = '', byteSize = 0,
                   url = '', path = '', pending = false, file = null }) {
    seq += 1
    return { key: `i${seq}`, idx, kind, filename, mediaType, byteSize, url, path, pending, file,
             name: filename || defaultName(idx) }
  }

  function fromSummary(att, url) {
    return entry({ idx: att.idx, kind: att.kind || 'image', filename: att.filename || '',
                   mediaType: att.media_type || '', byteSize: att.byte_size || 0,
                   url, path: pathOf(att.idx) })
  }

  /** Point the composable at a saved row, or at nothing for a composer. */
  async function bind(row) {
    reset()
    ownerId = row?.id ?? null
    generation += 1
    const mine = generation
    for (const att of row?.attachments || []) {
      if (att.kind === 'file') {
        items.value = [...items.value, fromSummary(att, '')]
        continue
      }
      // Best-effort per picture: one that cannot be fetched is left out
      // rather than breaking the strip.
      const url = await api.getBlobUrl(pathOf(att.idx)).catch(() => '')
      if (mine !== generation) { if (url) URL.revokeObjectURL(url); return }
      if (url) items.value = [...items.value, fromSummary(att, url)]
    }
  }

  async function upload(file, wantIdx = null) {
    const data_b64 = await toBase64(file)
    const body = { data_b64, filename: file.name || '' }
    if (wantIdx) body.idx = wantIdx
    const res = await api.post(`/${resource}/${ownerId}/attachments`, body)
    if (res.ok === false) throw new Error(res.msg || formatter().t('pipeline.use_attached_images.attach_failed'))
    return res.attachment
  }

  const taken = (item) => ({ idx: item.idx, kind: item.kind, filename: item.filename })

  function hold(file) {
    heldIdx += 1
    const kind = guessKind(file)
    const url = kind === 'image' ? URL.createObjectURL(file) : ''
    return entry({ idx: heldIdx, kind, filename: file.name || '', mediaType: file.type || '',
                   byteSize: file.size || 0, url, pending: true, file })
  }

  /**
   * Take every file in `source` (clipboardData, a DataTransfer, or a file
   * input).
   *
   * Resolves to `{ idx, kind, filename }` for each file it took, in order —
   * which is what the reference the caller writes at the caret is made of.
   * Empty is how a caller knows nothing was claimed and a text paste should
   * be left to the browser.
   */
  async function add(source) {
    const files = attachmentFilesFrom(source)
    if (!files.length) return []
    error.value = ''
    if (ownerId == null) {
      const held = files.map(hold)
      items.value = [...items.value, ...held]
      return held.map(taken)
    }
    busy.value = true
    const out = []
    try {
      for (const file of files) {
        const att = await upload(file)
        const url = att.kind === 'file' ? '' : URL.createObjectURL(file)
        const item = fromSummary({ ...att, filename: att.filename || file.name }, url)
        out.push(taken(item))
        items.value = [...items.value, item]
      }
    } catch (e) {
      // Partial success is kept: the files already uploaded are on the row,
      // and dropping their cards would hide rows that really exist.
      error.value = e?.message || formatter().t('pipeline.use_attached_images.attach_failed')
    } finally {
      busy.value = false
    }
    return out
  }

  async function remove(item) {
    if (item.pending) {
      drop(item)
      return true
    }
    const res = await api.del(pathOf(item.idx))
    if (res.ok === false) {
      error.value = res.msg || formatter().t('pipeline.use_attached_images.remove_failed')
      return false
    }
    drop(item)
    return true
  }

  function drop(item) {
    if (item.url) URL.revokeObjectURL(item.url)
    items.value = items.value.filter(i => i !== item)
  }

  /**
   * Upload everything held for a row that did not exist when it was pasted.
   * False when one upload was refused — the row is already saved by then, so
   * the caller reports the attachments rather than the capture as the failure.
   */
  async function flush(id) {
    ownerId = id
    const held = items.value.filter(i => i.pending)
    error.value = ''
    if (!held.length) return true
    busy.value = true
    try {
      for (const item of held) {
        const att = await upload(item.file, item.idx)
        // The server's index, not the one asked for: they agree for a row
        // this composer just created, and when they do not the reference in
        // the prose is stale — which `resolveAttachmentRefs` renders as
        // visible text rather than as a broken picture.
        Object.assign(item, { draftIdx: item.idx, idx: att.idx, kind: att.kind || item.kind, path: pathOf(att.idx),
                              filename: att.filename || item.filename, pending: false, file: null })
      }
      return true
    } catch (e) {
      error.value = e?.message || formatter().t('pipeline.use_attached_images.saved_without_image')
      return false
    } finally {
      busy.value = false
    }
  }

  // Object URLs outlive the component that made them, so a sheet closed with
  // thumbnails on screen would leak one blob per picture for the life of the
  // page.
  onUnmounted(() => { generation += 1; reset() })

  return { items, busy, error, bind, add, remove, flush, reset }
}
