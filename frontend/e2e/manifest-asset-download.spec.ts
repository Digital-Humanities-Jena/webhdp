import { test, expect } from '@playwright/test'
import { readFile } from 'node:fs/promises'

for (const splitOrigin of [false, true]) {
  test(`staged file streams through a native browser download (${splitOrigin ? 'split' : 'same'} origin)`, async ({ page }) => {
    const site = 'http://127.0.0.1:4173'
    const apiOrigin = splitOrigin ? 'http://localhost:4173' : site
    const base = apiOrigin + '/api/v1'
    const endpoint = '/sessions/2/records/8'
    const asset = 'archive%20edition.zip'
    let issued = false
    let received = false
    await page.route(site + '/native-download-check', route => route.fulfill({
      contentType: 'text/html', body: '<!doctype html><button>Download deposit</button>',
    }))
    await page.route(base + endpoint + '/manifest/download-grant', async route => {
      const headers = { 'Access-Control-Allow-Origin': site, 'Access-Control-Allow-Headers': 'Content-Type',
        'Access-Control-Allow-Methods': 'POST, OPTIONS', 'Content-Type':'application/json' }
      if (route.request().method() === 'OPTIONS') return route.fulfill({ status:204, headers })
      expect(route.request().postDataJSON()).toEqual({asset,transport:splitOrigin?'form':'cookie'})
      issued = true
      return route.fulfill({headers,body:JSON.stringify({data:splitOrigin?{grant:'purpose-bound'}:{ready:true}})})
    })
    await page.route(base + endpoint + '/manifest/stream*', async route => {
      const request=route.request()
      expect(issued).toBeTruthy()
      expect(request.url()).not.toContain('purpose-bound')
      expect(request.headers().authorization).toBeUndefined()
      if (splitOrigin) {
        expect(request.method()).toBe('POST')
        expect(Object.fromEntries(new URLSearchParams(request.postData()!))).toEqual({asset,grant:'purpose-bound'})
      } else {
        expect(request.method()).toBe('GET')
        expect(new URL(request.url()).searchParams.get('asset')).toBe(asset)
      }
      received = true
      return route.fulfill({body:Buffer.from('staged archive bytes'),headers:{
        'Content-Disposition':'attachment; filename="archive edition.zip"','Content-Type':'application/octet-stream',
      }})
    })
    await page.goto(site + '/native-download-check')
    await page.evaluate(async ({base,endpoint,asset}) => {
      const {downloadManifestAsset}=await import('/src/services/manifestAssetDownload.js')
      URL.createObjectURL = () => { throw Error('Download unexpectedly buffered a blob') }
      document.querySelector('button')!.onclick = () => downloadManifestAsset(endpoint,asset,new AbortController().signal,{
        defaults:{baseURL:base},post:async (path:string, body:object) => (await fetch(base+path,{
          method:'POST', headers:{'Content-Type':'application/json'},body:JSON.stringify(body),
        })).json(),
      })
    },{base,endpoint,asset})
    const [download] = await Promise.all([page.waitForEvent('download'),page.getByText('Download deposit').click()])
    expect(received).toBeTruthy()
    expect(download.suggestedFilename()).toBe('archive edition.zip')
    expect(await readFile((await download.path())!,'utf8')).toBe('staged archive bytes')
  })
}
