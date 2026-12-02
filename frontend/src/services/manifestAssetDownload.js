import api from './api'

/** Let the browser stream an attachment directly to its download destination. */
export async function downloadManifestAsset(endpoint, asset, signal, client = api) {
  if (!/^\/sessions\/[1-9]\d*\/records\/[1-9]\d*$/.test(endpoint)) throw new Error('Invalid deposit.')
  const base = new URL(client.defaults.baseURL, window.location.origin)
  const loopback = ['localhost', '127.0.0.1', '[::1]'].includes(base.hostname)
  if (base.username || base.password || base.search || base.hash ||
      (base.protocol !== 'https:' && !(base.protocol === 'http:' && (base.origin === window.location.origin || loopback)))) {
    throw new Error('Invalid download origin.')
  }
  const target = new URL(base.href)
  target.pathname = base.pathname.replace(/\/$/, '') + endpoint + '/manifest/stream'
  const transport = target.origin === window.location.origin ? 'cookie' : 'form'
  const response = await client.post(endpoint + '/manifest/download-grant', { asset, transport }, {
    signal, suppressGlobalError: true,
  })
  if (signal?.aborted) return
  if (transport === 'cookie') {
    target.searchParams.set('asset', asset)
    const link = document.createElement('a')
    link.href = target.href
    link.referrerPolicy = 'no-referrer'
    document.body.append(link)
    link.click()
    link.remove()
    return
  }
  // With independent frontend and API origins, third-party cookies may be disabled.
  // This form only posts the asset-bound grant to this installation's configured API.
  const grant = response?.data?.grant
  if (!grant) throw new Error('A download grant is unavailable.')
  const form = document.createElement('form')
  form.method = 'post'
  form.action = target.href
  form.hidden = true
  for (const [name, value] of Object.entries({ asset, grant })) {
    const field = document.createElement('input')
    field.type = 'hidden'
    field.name = name
    field.value = value
    form.append(field)
  }
  document.body.append(form)
  form.submit()
  form.remove()
}
