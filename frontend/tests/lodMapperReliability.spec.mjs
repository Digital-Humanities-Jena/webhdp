import { Blob } from 'node:buffer'
import { mount, flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import LodMapper from '../src/components/workflow/LodMapper.vue'
import { useWorkflowStore } from '../src/stores/workflow'
const api = vi.hoisted(() => ({ post: vi.fn(), get: vi.fn() }))
vi.mock('@/services/api', () => ({ default: api }))
vi.mock('@/composables/useToast', () => ({ useToast: () => ({ success: vi.fn(), warning: vi.fn(), error: vi.fn() }) }))
let wrapper
beforeEach(async () => {
  vi.resetAllMocks()
  setActivePinia(createPinia())
  useWorkflowStore().sessionId = 1
  api.get.mockResolvedValue({ data: { config: {} } })
  api.post.mockResolvedValue({ success: true, data: { columns: ['filename', 'title'], suggested_row_index: 0 } })
  wrapper = mount(LodMapper, { props: { msfPath: '/session/msf.csv', templateId: 7 } })
  await flushPromises()
})
const button = label => wrapper.findAll('button').find(b => b.text().includes(label))
describe('LOD preview reliability', () => {
  it('loads source columns and discards a late response after switching formats', async () => {
    expect(api.post).toHaveBeenCalledWith('/edm/msf-columns', expect.objectContaining({ session_id: 1 }))
    let resolve
    api.post.mockImplementation(() => new Promise(r => { resolve = r }))
    await button('Test Mapping').trigger('click')
    await button('EDM-XML').trigger('click')
    resolve({ success: true, data: { xml: 'OLD RESULT', validation: { valid: true } } })
    await flushPromises()
    expect(wrapper.text()).not.toContain('OLD RESULT')
    expect(wrapper.text()).not.toContain('Valid EDM-XML')
    wrapper.unmount()
  })
  it('shows validation unavailable and only sends the EDM template to EDM', async () => {
    await button('IIIF').trigger('click')
    api.post.mockResolvedValue({ success: true, data: {} })
    await button('Test Mapping').trigger('click')
    await flushPromises()
    const payload = api.post.mock.calls.at(-1)[1]
    expect(payload.template_id).toBeUndefined()
    expect(wrapper.get('[role="alert"]').text()).toContain('Validation is unavailable')
    wrapper.unmount()
  })
  it('selects the worksheet modality and does not send an implicit access or license rule', async () => {
    wrapper.unmount()
    api.post.mockResolvedValue({ success: true, data: {
      columns: ['filename', 'title', 'License'], suggested_row_index: 0,
      sample_records: [
        { row_index: 0, filename: 'record.glb', label: 'record.glb', modality: '3d' },
        { row_index: 1, filename: 'folder/portrait.jpg', label: 'folder/portrait.jpg', modality: 'image' },
      ],
    } })
    wrapper = mount(LodMapper, { props: { msfPath: '/session/msf.csv', templateId: 7 } })
    await flushPromises()
    await wrapper.get('#lod-sample-row').setValue('1')
    expect(button('Image').attributes('aria-pressed')).toBe('true')

    api.post.mockResolvedValue({ success: true, data: {
      row_index_used: 1, source_filename: 'portrait.jpg',
      metadata: { license: 'cc-by-nc-4.0', access_right: 'restricted' },
      validation: { valid: true },
    } })
    await button('Test Mapping').trigger('click')
    await flushPromises()
    const [url, payload] = api.post.mock.calls.at(-1)
    expect(url).toBe('/metadata/test-mapping')
    expect(payload).toMatchObject({ modality: 'image', row_index: 1 })
    expect(payload.mapping_config).not.toHaveProperty('zenodo:license')
    expect(payload.mapping_config).not.toHaveProperty('zenodo:access_right')
    expect(payload.mapping_config).not.toHaveProperty('zenodo:publication_date')
    expect(wrapper.text()).toContain('Zenodo has not received or validated it')
    expect(wrapper.text()).toContain('folder/portrait.jpg')
    wrapper.unmount()
  })
  it('imports legacy IIIF identifiers and exports container-specific fields', async () => {
    wrapper.unmount()
    const legacyId = { source: 'static', value: 'https://example.org/objects/1/legacy' }
    const sceneId = { source: 'static', value: 'https://example.org/objects/1/scene' }
    wrapper = mount(LodMapper, { props: {
      msfPath: '/session/msf.csv',
      templateId: 7,
      initialMapping: { iiif: {
        '3d': { 'iiif:canvasId': legacyId, 'iiif:sceneId': sceneId, 'iiif:pointZ': { source: 'static', value: 0 } },
        image: { 'iiif:sceneId': legacyId, 'iiif:modelId': { source: 'static', value: 'https://example.org/photo.jpg' } },
        sound: { 'iiif:canvasId': legacyId },
      } },
    } })
    await flushPromises()
    expect(wrapper.text()).toContain('Scene ID')
    expect(wrapper.text()).not.toContain('Canvas Width')
    api.post.mockResolvedValue({ success: true, data: { json: '{}', validation: { valid: true } } })
    await button('Test Mapping').trigger('click')
    await flushPromises()
    const mapping = api.post.mock.calls.at(-1)[1].mapping_config
    expect(mapping['iiif:sceneId']).toMatchObject(sceneId)
    expect(mapping['iiif:pointZ'].value).toBe(0)
    expect(mapping['iiif:canvasId']).toBeUndefined()

    await button('Image').trigger('click')
    expect(wrapper.text()).toContain('Canvas Width')
    expect(wrapper.get('#lod-iiif-image-iiif-canvasId-value').element.value).toBe(legacyId.value)
    expect(wrapper.get('#lod-iiif-image-iiif-contentId-value').element.value).toBe('https://example.org/photo.jpg')
    expect(wrapper.text()).toContain('Latitude')
    await button('Sound').trigger('click')
    expect(wrapper.text()).toContain('Timeline ID')
    expect(wrapper.get('#lod-iiif-sound-iiif-timelineId-value').element.value).toBe(legacyId.value)
    expect(wrapper.get('#lod-iiif-sound-iiif-canvasId-value').element.value).toBe(legacyId.value)
    expect(wrapper.text()).not.toContain('Canvas Width')
    wrapper.unmount()
  })
  it('keeps known metadata errors distinct from a concurrent validator outage', async () => {
    await button('EDM-XML').trigger('click')
    api.post.mockResolvedValue({ success: true, data: { xml: '<invalid/>', validation: {
      valid: false, status: 'invalid', errors: ['Title is missing'], details: { remote: { valid: false, status: 'unavailable' } },
    } } })
    await button('Test Mapping').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Validation Failed')
    expect(wrapper.text()).not.toContain('Unverified · validator unavailable')
    wrapper.unmount()
  })
  it('labels an EDM preview as a sample and exports its XML and validation report', async () => {
    const xml = '<rdf:RDF/>'
    const validation = {
      valid: true,
      details: { remote: { validation_results: [{ step: 'VALIDATE_EXTERNAL', status: 'PASSED', valid: true }] } },
    }
    await button('EDM-XML').trigger('click')
    api.post.mockResolvedValue({ success: true, data: { xml, validation, row_index_used: 0, source_filename: 'object.glb' } })
    await button('Test Mapping').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('EDM sample checks passed')
    expect(wrapper.text()).toContain('uses an example deposit URL')
    expect(wrapper.text()).toContain('VALIDATE EXTERNAL')

    const downloads = []
    const createUrl = vi.fn(() => 'blob:sample')
    const revokeUrl = vi.fn()
    vi.stubGlobal('Blob', Blob)
    vi.stubGlobal('URL', { createObjectURL: createUrl, revokeObjectURL: revokeUrl })
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function () {
      downloads.push(this.download)
    })
    try {
      await button('Download sample XML').trigger('click')
      await button('Download validation report').trigger('click')
      expect(downloads).toEqual(['edm-sample.xml', 'edm-sample-validation.json'])
      expect(await createUrl.mock.calls[0][0].text()).toBe(xml)
      const report = JSON.parse(await createUrl.mock.calls[1][0].text())
      expect(report).toMatchObject({ row_index: 0, source_filename: 'object.glb', validation })
      expect(revokeUrl).toHaveBeenCalledTimes(2)
    } finally {
      click.mockRestore()
      vi.unstubAllGlobals()
      wrapper.unmount()
    }
  })
  it('provides CIDOC and JSON-LD previews with shared mappings', async () => {
    await button('CIDOC-CRM').trigger('click')
    api.post.mockResolvedValue({ success: true, data: { xml: '<rdf/>', validation: { valid: true } } })
    await button('Test Mapping').trigger('click')
    await flushPromises()
    expect(api.post.mock.calls.at(-1)[0]).toBe('/edm/test-linked-mapping')
    await button('JSON-LD').trigger('click')
    expect(wrapper.text()).not.toContain('<rdf/>')
    expect(wrapper.text()).toContain('same digital dataset')
    wrapper.unmount()
  })
  it('previews current metadata and provider, then invalidates the result when provider changes', async () => {
    useWorkflowStore().submissionMetadata = { title: 'Actual record', creators: [{ name: 'Museum' }] }
    await wrapper.setProps({ provider: 'Museum provider' })
    await button('EDM-XML').trigger('click')
    api.post.mockResolvedValue({ success: true, data: { xml: '<rdf/>', validation: { valid: true } } })
    await button('Test Mapping').trigger('click')
    await flushPromises()
    const payload = api.post.mock.calls.at(-1)[1]
    expect(payload.zenodo_record.metadata).toMatchObject({ title: 'Actual record', edm_provider: 'Museum provider' })
    expect(payload.zenodo_record.files).toEqual([])
    expect(payload.zenodo_mapping).toBeDefined()
    expect(wrapper.text()).toContain('<rdf/>')
    await wrapper.setProps({ provider: 'Another provider' })
    expect(wrapper.text()).not.toContain('<rdf/>')
    wrapper.unmount()
  })

})
