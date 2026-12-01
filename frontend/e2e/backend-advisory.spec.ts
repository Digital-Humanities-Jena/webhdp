import { expect, test } from '@playwright/test'
import { readFile } from 'node:fs/promises'
import { mockCurrentUser, mockSetupStatus, seedAuthToken } from './support/api'

const backend = 'http://127.0.0.1:4876'
test.skip(!process.env.WEBHDP_BROWSER_TESTING, 'Run with the isolated backend browser configuration.')

test('batch metadata keeps unsupported records on hold and downloads the verified draft', async ({ page, request }) => {
  const seed = await request.post(backend + '/__test__/advisory/fixture')
  expect(seed.ok()).toBe(true)
  const fixture = await seed.json()
  await seedAuthToken(page, fixture.owner_token)
  await mockSetupStatus(page, true)
  await mockCurrentUser(page, { id: fixture.owner_id, email: 'catalogue@example.org', role: 'user', capabilities: [], groups: [], institutions: [], memberships: [] })
  await page.goto('/workflow/edm-selection?resume=workflow&sessionId=' + fixture.session_id)
  await page.getByRole('button', { name: 'Open advisory mapping' }).click()
  const panel = page.locator('#advisory-workspace')
  await panel.getByLabel('Source contract').selectOption({ label: 'Catalogue records' })
  await expect(panel.getByLabel('Mapping method').locator('option:checked')).toHaveText('Verified rules only')
  await panel.getByRole('checkbox', { name: 'Zenodo Metadata' }).check()
  const accepted = page.waitForResponse(response => response.url().endsWith('/advisory/runs') && response.request().method() === 'POST')
  await panel.getByRole('button', { name: 'Start local mapping' }).click()
  expect((await accepted).status()).toBe(202)
  expect((await request.post(backend + '/__test__/advisory/work')).ok()).toBe(true)
  await expect(panel.getByRole('status')).toContainText('completed')
  await expect(panel.getByRole('status')).toContainText('2 of 2 entries mapped')
  const readyEntry = panel.locator('summary').filter({ hasText: /Entry\s+1\b/ })
  await readyEntry.click()
  const downloadEvent = page.waitForEvent('download')
  await readyEntry.locator('..').getByRole('button', { name: 'Download Zenodo Metadata artifact' }).click()
  const downloaded = await downloadEvent
  const path = await downloaded.path()
  expect(path).toBeTruthy()
  const artifact = JSON.parse(await readFile(path!, 'utf-8'))
  expect(artifact.metadata).toMatchObject({ title: 'Tile survey', license: 'cc-by-nc-sa-4.0', access_right: 'open' })
  const heldEntry = panel.locator('summary').filter({ hasText: /Entry\s+2\b/ })
  await heldEntry.click()
  const held = heldEntry.locator('..')
  await expect(held).toContainText('Expected a published Zenodo record.')
  await expect(held.getByRole('button', { name: 'Download Zenodo Metadata artifact' })).toHaveCount(0)
})
