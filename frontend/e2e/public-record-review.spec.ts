import { expect, test } from '@playwright/test'
import { apiV1, fulfillJson, mockSetupStatus } from './support/api'

const path = '/p/records/zenodo/42'
const endpoint = '/public/records/zenodo/42'
const zenodo = 'https://zenodo.org/api/records/42/files/'
const model = zenodo + 'model.glb/content'
const record = {
  title: 'Sculpture study', environment: 'zenodo', zenodo_record_id: '42',
  public_url: 'http://127.0.0.1:4173' + path,
  zenodo_url: 'https://zenodo.org/records/42',
  file_count: 2,
  files: [
    { filename: 'model.glb', size: 1024, download_url: model },
    { filename: 'archive.zip', size: 2048, download_url: zenodo + 'archive.zip/content' },
  ],
  model_preview: { can_inline_preview: true, is_3d_record: true, filename: 'model.glb', format: 'glb', url: model },
}

test.beforeEach(async ({ page }) => {
  await mockSetupStatus(page)
  await page.addInitScript(() => localStorage.setItem('webhdp_cookie_notice_v1', 'accepted'))
})

test('recovers an unavailable record and browses older editions with no manifest', async ({ page }) => {
  let accessible = false
  await page.route(apiV1(endpoint), route => accessible
    ? fulfillJson(route, { data: record })
    : fulfillJson(route, { error: 'Temporarily unavailable' }, 503))
  await page.route(apiV1(endpoint + '/manifest'), route => fulfillJson(route, { data: { status: 'not_present' } }))

  await page.goto(path + '?temporary=example')
  await expect(page.getByRole('heading', { name: 'Record unavailable' })).toBeVisible()
  accessible = true
  await page.getByRole('button', { name: 'Try again' }).click()
  await expect(page.getByRole('heading', { level: 1, name: record.title })).toBeVisible()
  await page.getByRole('button', { name: 'Discover renditions' }).click()
  await expect(page.getByText('No Heritage Deposit Manifest was found for this edition.')).toBeVisible()
  await page.getByRole('link', { name: 'Browse record files' }).click()
  await expect(page).toHaveURL(/#public-files$/)
  await expect(page.getByRole('link', { name: 'Open archive.zip on Zenodo' })).toHaveAttribute('href', zenodo + 'archive.zip/content')
  const discovery = await page.locator('head link[type="application/json+oembed"]').getAttribute('href')
  expect(new URL(discovery!).searchParams.get('url')).toBe(record.public_url)
})

test('retains the manifest and shows archive fallback after an interrupted rendition read', async ({ page }) => {
  await page.route(apiV1(endpoint), route => fulfillJson(route, { data: record }))
  const archive = zenodo + 'archive.zip/content'
  const rendition = {
    id: '#delivery', name: 'Archived mesh', subject: 'Sculpture study', type: '3D model', primary: true,
    entry: { name: 'scan.glb', media_type: 'model/gltf-binary', member: 'delivery/scan.glb',
      sha256: 'a'.repeat(64),
      download: zenodo + 'archive.zip/container/delivery/scan.glb', fallback: { download: archive, memberPath: 'delivery/scan.glb' } },
  }
  let first = true
  await page.route(apiV1(endpoint + '/manifest'), route => {
    const selection = new URL(route.request().url()).searchParams.get('representation')
    if (!selection) return fulfillJson(route, { data: { status: 'available', representations: [rendition] } })
    if (first) {
      first = false
      return route.abort('failed')
    }
    return fulfillJson(route, { data: { status: 'available', representation: rendition } })
  })

  await page.goto(path)
  await page.getByRole('button', { name: 'Discover renditions' }).click()
  const entry = page.getByRole('button', { name: 'Archived mesh' })
  await entry.click()
  await expect(page.getByText('The manifest could not be updated.', { exact: false })).toBeVisible()
  await entry.click()
  await expect(page.getByRole('link', { name: 'Open archive member on Zenodo' })).toHaveAttribute('href', rendition.entry.download)
  await expect(page.getByRole('link', { name: 'Download archive from Zenodo' })).toHaveAttribute('href', archive)
  await expect(page.getByText('delivery/scan.glb', { exact: true })).toBeVisible()
  await page.getByText('Declared SHA-256', { exact: true }).click()
  await expect(page.getByText(rendition.entry.sha256, { exact: true })).toBeVisible()
})

test('retries the same public model with a fresh viewer URL and preserves the direct link', async ({ page }) => {
  await page.route(apiV1(endpoint), route => fulfillJson(route, { data: record }))
  const canonical = new URL(model)
  const modelRequests: string[] = []
  await page.route(url => url.origin === canonical.origin && url.pathname === canonical.pathname, route => {
    modelRequests.push(route.request().url())
    return route.abort('failed')
  })
  await page.goto(path)
  const load = page.getByRole('button', { name: 'Load 3D preview' })
  const retry = page.getByRole('button', { name: 'Retry 3D preview' })
  const file = page.getByRole('link', { name: 'Open model file on Zenodo' })
  await expect(load).toBeVisible()
  expect(modelRequests).toHaveLength(0)

  async function expectFailedRequest(button: typeof load, requestCount: number) {
    await button.click()
    await expect.poll(() => modelRequests.length).toBe(requestCount)
    await expect(page.getByText('This browser could not load the 3D preview.', { exact: false })).toBeVisible()
    await expect(file).toHaveAttribute('href', model)
  }

  await expectFailedRequest(load, 1)
  expect(modelRequests[0]).toBe(model)
  await expectFailedRequest(retry, 2)
  await expectFailedRequest(retry, 3)
  await page.reload()
  await expectFailedRequest(load, 4)
  await expectFailedRequest(retry, 5)

  const retries = [modelRequests[1], modelRequests[2], modelRequests[4]].map(value => new URL(value))
  const retryKeys = retries.map(url => url.searchParams.get('webhdp_preview_retry'))
  for (const url of retries) {
    expect(url.origin).toBe(canonical.origin)
    expect(url.pathname).toBe(canonical.pathname)
    expect(Array.from(url.searchParams.keys())).toEqual(['webhdp_preview_retry'])
  }
  expect(retryKeys.every(Boolean)).toBe(true)
  expect(new Set(retryKeys).size).toBe(retryKeys.length)
})
