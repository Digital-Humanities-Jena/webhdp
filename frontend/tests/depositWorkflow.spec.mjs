import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const api = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn() }))
vi.mock('@/services/api', () => ({ default: api }))

import DepositLayoutControl from '@/components/deposits/DepositLayoutControl.vue'
import DepositManifestPanel from '@/components/deposits/DepositManifestPanel.vue'
import DepositEntitiesPanel from '@/components/deposits/DepositEntitiesPanel.vue'
import SubmissionOutcomes from '@/components/workflow/SubmissionOutcomes.vue'
import { RouterLinkStub } from './helpers/router.mjs'

const button = (wrapper, text) => wrapper.findAll('button').find(item => item.text() === text)

beforeEach(() => {
  api.get.mockReset()
  api.put.mockReset()
})

describe('deposit layout', () => {
  it('restores a saved layout, saves changes, and emits their readiness state', async () => {
    const saved = { layout: 'grouped', title: 'Excavation campaign', groups: [] }
    api.get.mockResolvedValue({ data: saved })
    api.put.mockImplementation(async (_, value) => ({ data: value }))
    const wrapper = mount(DepositLayoutControl, { props: {
      sessionId: 7, files: [{ relative_path: 'shells/a.glb' }, { relative_path: 'shells/b.glb' }],
    } })
    await flushPromises()
    expect(wrapper.get('input[value="grouped"]').element.checked).toBe(true)
    expect(wrapper.get('input[type="text"]').element.value).toBe(saved.title)
    expect(wrapper.text()).toContain('2 selected entities in one deposit.')
    await wrapper.get('input[type="text"]').setValue('Revised campaign')
    expect(wrapper.emitted('state').at(-1)[0].dirty).toBe(true)
    await button(wrapper, 'Save deposit layout').trigger('click')
    await flushPromises()
    expect(api.put).toHaveBeenLastCalledWith('/sessions/7/deposit-layout', { ...saved, title: 'Revised campaign' }, expect.any(Object))
    expect(wrapper.emitted('state').at(-1)[0].dirty).toBe(false)
    wrapper.unmount()
  })

  it('shows entity IDs and pages through a single deposit membership', async () => {
    api.get.mockImplementation(async (_, { params }) => ({ data: {
      layout: 'grouped', title: 'Campaign', page: params.page, has_more: params.page === 1, total: 21,
      entities: [{ entity_key: `entity-${params.page}`, title: `Object ${params.page}`, source_path: 'subset/object.glb',
        files: [{ file_id: params.page, deposit_key: 'stable-model.glb', file_purpose: 'main' }],
      }],
    } }))
    const wrapper = mount(DepositEntitiesPanel, { props: { endpoint: '/sessions/7/records/8' } })
    await flushPromises()
    expect(wrapper.text()).toContain('21 entities')
    expect(wrapper.text()).toContain('entity-1')
    expect(wrapper.text()).toContain('stable-model.glb')
    await button(wrapper, 'Next').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('entity-2')
    expect(wrapper.text()).toContain('Page 2')
    expect(button(wrapper, 'Next').element.disabled).toBe(true)
    await wrapper.get('input[type="search"]').setValue('known identity')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.get).toHaveBeenLastCalledWith('/sessions/7/records/8/entities', expect.objectContaining({ params: { page: 1, q: 'known identity' } }))
    wrapper.unmount()
  })

  it('caps the rendered entity rows for a large grouped deposit', async () => {
    const row = { record_id: 8, group_key: 'survey', group_title: 'Survey deposit', status: 'completed', publication_status: 'draft',
      record_route: '/sessions/7/records/8', next_action: { label: 'Review', route: '/sessions/7/records/8' } }
    const wrapper = mount(SubmissionOutcomes, { props: { outcomes: {
      summary: { total: 25, completed: 25, needs_attention: 0, drafts: 1, published: 0 },
      records: Array.from({ length: 25 }, (_, i) => ({ ...row, entity_key: `key-${i}`, filename: `${i}.glb` })),
    } }, global: { stubs: { RouterLink: RouterLinkStub } } })
    expect(wrapper.findAll('details')).toHaveLength(20)
    await button(wrapper, 'Next').trigger('click')
    expect(wrapper.findAll('details')).toHaveLength(5)
    expect(wrapper.text()).toContain('Entity key-24')
    expect(wrapper.text()).toContain('25 entities · 1 deposit')
    wrapper.unmount()
  })

  it('keeps processing outcomes for each entity while showing a single deposit', () => {
    const row = { record_id: 8, group_key: 'survey', group_title: 'Survey deposit', status: 'completed', publication_status: 'draft',
      record_route: '/sessions/7/records/8', next_action: { label: 'Review', route: '/sessions/7/records/8' } }
    const wrapper = mount(SubmissionOutcomes, { props: { outcomes: {
      summary: { total: 2, completed: 2, needs_attention: 0, drafts: 1, published: 0 },
      records: [
        { ...row, entity_key: 'test-one', filename: 'a.glb' },
        { ...row, entity_key: 'test-two', filename: 'b.glb' },
      ],
    } }, global: { stubs: { RouterLink: RouterLinkStub } } })
    expect(wrapper.text()).toContain('2 entities · 1 deposit')
    expect(wrapper.text()).toContain('Entity test-one')
    expect(wrapper.text()).toContain('Entity test-two')
  })
})

describe('deposit discovery', () => {
  it('discovers and opens an archived representation with an explicit fallback', async () => {
    const rendition = { id: '#model', type: '3d-access', primary: true, name: 'Scan', subject: 'Drum',
      entry: { name: 'drum.glb', bytes: '4048', media_type: 'model/gltf-binary',
        download: 'https://zenodo.org/records/1/files/archive.zip/container/model/drum.glb',
        fallback: { download: 'https://zenodo.org/records/1/files/archive.zip', memberPath: 'model/drum.glb', archiveBytes: 5000 },
      },
    }
    const loadManifest = vi.fn(async (options) => ({ data: options.representation
      ? { status: 'available', page: options.page, representation: { ...rendition, dependency_access: 'incomplete', assets: [] } }
      : { status: 'available', page: options.page, profile: '1.0.0', descriptor_url: 'https://zenodo.org/records/1/files/ro-crate-metadata.json', representations: [rendition] },
    }))
    const wrapper = mount(DepositManifestPanel, { props: { loadManifest, sourceKey: 'zenodo/1' } })
    expect(loadManifest).not.toHaveBeenCalled()
    await button(wrapper, 'Discover renditions').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Public descriptor verified')
    await button(wrapper, 'Scan').trigger('click')
    await flushPromises()
    expect(loadManifest).toHaveBeenLastCalledWith({ page: 1, representation: '#model' }, expect.any(AbortSignal))
    expect(wrapper.text()).toContain('Path inside archive model/drum.glb')
    expect(wrapper.text()).toContain('Some related files are unavailable')
    expect(wrapper.findAll('a').find(item => item.text() === 'Download archive from Zenodo').attributes('href')).toBe('https://zenodo.org/records/1/files/archive.zip')
    await wrapper.setProps({ sourceKey: 'zenodo/2' })
    expect(wrapper.text()).not.toContain('drum.glb')
    wrapper.unmount()
  })

  it('clears staged previews when a pending or invalid package is reported', async () => {
    const loadManifest = vi.fn()
      .mockResolvedValueOnce({ data: { status: 'pending' } })
      .mockResolvedValueOnce({ data: { status: 'invalid' } })
    const wrapper = mount(DepositManifestPanel, { props: { loadManifest, sourceKey: 'session/1', eager: true } })
    await flushPromises()
    expect(wrapper.text()).toContain('Awaiting a verified Zenodo draft manifest')
    await button(wrapper, 'Refresh manifest').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('manifest failed validation')
    expect(wrapper.find('a').exists()).toBe(false)
    wrapper.unmount()
  })
})
