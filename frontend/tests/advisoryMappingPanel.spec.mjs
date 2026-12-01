import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import AdvisoryMappingPanel from '../src/components/workflow/AdvisoryMappingPanel.vue'

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }))
vi.mock('@/services/api', () => ({ default: api }))
const base = '/sessions/73/advisory'
const profiles = ['edm', 'crm', 'mods', 'zenodo']
const run = { id: 'my-run', status: 'completed', phase: 'mapping', contract: 'museum', profiles: ['crm'], created_at: '2026-11-28T10:00:00Z', source_sha256: 'msf-digest', fingerprint: 'run-digest', total_rows: 26, processed_rows: 26 }
const row = { position: 0, asset: 'bowl.glb', proposals: { crm: { selections: { production_place: 'F2', preferred_identifier: 'REVIEW' },
  sources: { F2: { column: 'Place of making', column_index: 1, value_sha256: 'place-digest' } } } }, result: {
  status: 'local_ready', row_sha256: 'row-digest', profiles: { crm: { status: 'local_ready', profile_version: 'physical-1', issues: [],
    fields: {
      object_type: { status: 'verified', value: 'Bowl', evidence: { provider: 'met', path: 'objectName', response_sha256: 'provider-digest' } },
      production_place: { status: 'held', reason: 'Unspecified role' },
    }, artifact: { sha256: 'output-digest' } } },
} }
const button = (el, text) => el.findAll('button').find(b => b.text() === text)
const ok = data => ({ success: true, data: structuredClone(data) })
let state, wrapper
beforeEach(() => {
  vi.resetAllMocks()
  state = { can_manage: true, can_compute: true, contracts: [{ id: 'museum', label: 'Museum worksheet' }], profiles, runs: [] }
  api.get.mockImplementation(async (url, opts) => {
    if (url === base) return ok(state)
    if (url === base + '/runs/my-run') return ok({ run: state.runs[0], total: 26, rows: opts.params.offset ? [{ ...row, position: 25 }] : [row] })
    throw new Error('Unexpected request')
  })
  wrapper = mount(AdvisoryMappingPanel, { props: { sessionId: 73 } })
})
afterEach(() => { wrapper.unmount(); vi.restoreAllMocks(); vi.unstubAllGlobals() })
async function open() {
  await button(wrapper, 'Open advisory mapping').trigger('click')
  await flushPromises()
}

it('opens on demand and retries the same rules-only request without losing the target standards', async () => {
  expect(api.get).not.toHaveBeenCalled()
  await open()
  expect(wrapper.findAll('input[type="checkbox"]')).toHaveLength(4)
  await wrapper.get('input[value="edm"]').setValue(true)
  await wrapper.get('input[value="mods"]').setValue(true)
  api.post.mockRejectedValueOnce(new Error('Connection interrupted'))
  await wrapper.get('form').trigger('submit')
  await flushPromises()
  expect(wrapper.get('[role="alert"]').text()).toContain('Connection interrupted')
  api.post.mockImplementationOnce(async () => { state.runs = [run]; return ok(run) })
  await wrapper.get('form').trigger('submit')
  await flushPromises()
  const [url, body] = api.post.mock.calls[0]
  expect(url).toBe(base + '/runs')
  expect(body).toMatchObject({ contract: 'museum', profiles: ['edm','mods'], model_profile: null, request_key: expect.stringMatching(/^[0-9a-f]{32}$/) })
  expect(api.post.mock.calls[1][1]).toEqual(body)
  expect(wrapper.text()).toContain('26 of 26 entries mapped')
})

it('shows verified values, blocked fields, provenance and read-only proposals to a session reader', async () => {
  state.can_manage = false
  state.runs = [{ ...run, coverage: { crm: {
    local_ready: 18, partial: 3, held: 5, verified_fields: 78, omitted_fields: 5, held_fields: 21,
  } } }]
  await open()
  expect(wrapper.find('form').exists()).toBe(false)
  for (const item of ['Place of making', 'Unresolved', 'place-digest', 'Bowl', 'Unspecified role', 'F2', 'provider-digest', 'output-digest', 'row-digest', 'msf-digest', 'run-digest']) {
    expect(wrapper.text()).toContain(item)
  }
  expect(wrapper.text()).toContain('Model proposals (read-only)')
  expect(wrapper.get('table caption').text()).toBe('Coverage across the run')
  expect(wrapper.get('tbody').findAll('td').map(cell => cell.text())).toEqual(['18','3','5','78','5','21'])
  const objectUrl = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:download')
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
  api.get.mockResolvedValueOnce(new Blob(['<rdf/>']))
  await button(wrapper, 'Download CIDOC CRM artifact').trigger('click')
  await flushPromises()
  expect(api.get).toHaveBeenLastCalledWith(base + '/runs/my-run/rows/0/crm/artifact', expect.objectContaining({ responseType: 'blob' }))
  expect(objectUrl).toHaveBeenCalled()
  api.get.mockResolvedValueOnce(new Blob(['{}\n']))
  await button(wrapper, 'Download evidence manifest').trigger('click')
  await flushPromises()
  expect(api.get).toHaveBeenLastCalledWith(base + '/runs/my-run/manifest', expect.objectContaining({ responseType: 'blob' }))
  await button(wrapper, 'Next').trigger('click')
  await flushPromises()
  expect(api.get).toHaveBeenLastCalledWith(base + '/runs/my-run', expect.objectContaining({ params: { offset: 25, limit: 25 } }))
  expect(wrapper.text()).toContain('Entry 26')
  expect(wrapper.get('tbody').find('td').text()).toBe('18')
})

it('offers CPU proposals only with the allocation permission and only downloads artifacts from completed runs', async () => {
  state.can_compute = false
  state.runs = [{ ...run, status: 'running' }]
  await open()
  expect(wrapper.find('option[value="e4b"]').exists()).toBe(false)
  expect(button(wrapper, 'Download CIDOC CRM artifact')).toBeUndefined()
  api.post.mockImplementationOnce(async () => { state.runs[0] = { ...run, status: 'cancelled' }; return ok(state.runs[0]) })
  await button(wrapper, 'Cancel run').trigger('click')
  await flushPromises()
  expect(api.post).toHaveBeenCalledWith(base + '/runs/my-run/cancel', {}, expect.anything())
  expect(wrapper.text()).toContain('cancelled')
  expect(button(wrapper, 'Download CIDOC CRM artifact')).toBeUndefined()
  expect(button(wrapper, 'Download evidence manifest')).toBeDefined()
})

it('restricts CPU model choices to the profiles configured for this installation', async () => {
  state.model_profiles = ['e4b']
  state.contracts[0].model_columns = ['Object title', 'Place']
  state.contracts[0].model_policy_sha256 = 'a'.repeat(64)
  await open()
  expect(wrapper.find('option[value="e4b"]').exists()).toBe(true)
  expect(wrapper.find('option[value="26b"]').exists()).toBe(false)
  const method = wrapper.findAll('select').find(s => s.find('option[value="e4b"]').exists())
  await method.setValue('e4b')
  expect(wrapper.text()).toContain('Object title, Place')
  state.model_profiles = []
  await button(wrapper, 'Refresh').trigger('click')
  await flushPromises()
  expect(method.findAll('option')).toHaveLength(1)
  await wrapper.get('input[value="edm"]').setValue(true)
  api.post.mockRejectedValueOnce(new Error('Unavailable'))
  await wrapper.get('form').trigger('submit')
  expect(api.post.mock.calls[0][1].model_profile).toBe(null)
})


it('keeps CPU mode out of contracts with no column policy and reports incomplete proposals separately', async () => {
  state.model_profiles = ['e4b']
  state.runs = [{ ...run, model_profile: 'e4b', mapping_outcomes: { local_ready: 1, partial: 2, held: 3 },
    proposal_summary: { state: 'incomplete', eligible: 6, suggested: 2, abstained: 1, skipped: 0, remaining: 3, confirmed_deadlines: 1, batch_limit: 4 } }]
  await open()
  expect(wrapper.find('option[value="e4b"]').exists()).toBe(false)
  expect(wrapper.text()).toContain('1 ready, 2 partial, 3 held')
  expect(wrapper.text()).toContain('Confirmed CPU timeouts · 1. Batch limit · 4 entries.')
  expect(wrapper.text()).toContain('Incomplete')
  expect(wrapper.text()).toContain('3 outstanding field decisions')
  expect(button(wrapper, 'Download CIDOC CRM artifact')).toBeDefined()
})

it('shows which model candidate the source contract held', async () => {
  state.runs = [run]
  const displayed = structuredClone(row)
  displayed.proposals.crm.selections.production_place = 'REVIEW'
  displayed.proposals.crm.model_selections = { production_place: 'F2', preferred_identifier: 'REVIEW' }
  displayed.proposals.crm.policy_holds = { production_place: { reason: 'Unapproved source role.', model_selection: 'F2' } }
  api.get.mockImplementation(async url => url === base ? ok(state) : ok({ run, total: 1, rows: [displayed] }))
  await open()
  expect(wrapper.text()).toContain('Held by source contract')
  expect(wrapper.text()).toContain('Model returned Place of making.')
})

it('binds CPU requests to the reviewed column policy and clears a stale choice', async () => {
  state.model_profiles = ['e4b']
  Object.assign(state.contracts[0], { model_columns: ['Object title'], model_policy_sha256: 'a'.repeat(64) })
  await open()
  const method = wrapper.findAll('select').find(s => s.find('option[value="e4b"]').exists())
  await method.setValue('e4b')
  await wrapper.get('input[value="edm"]').setValue(true)
  api.post.mockRejectedValue(new Error('Unavailable'))
  await wrapper.get('form').trigger('submit')
  await flushPromises()
  expect(api.post.mock.calls[0][1].model_policy_sha256).toBe('a'.repeat(64))
  Object.assign(state.contracts[0], { model_columns: ['Object title', 'Place'], model_policy_sha256: 'b'.repeat(64) })
  await button(wrapper, 'Refresh').trigger('click')
  await flushPromises()
  expect(wrapper.text()).toContain('The approved CPU columns changed.')
  await wrapper.get('form').trigger('submit')
  expect(api.post.mock.calls[1][1].model_profile).toBe(null)
  expect(api.post.mock.calls[1][1]).not.toHaveProperty('model_policy_sha256')
})
