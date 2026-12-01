<template>
  <section class="rounded-lg border border-gray-200 text-gray-900">
    <div class="p-4 sm:flex sm:items-center sm:justify-between sm:gap-4">
      <div>
        <h2 class="text-lg font-semibold">Advisory Intelligence</h2>
        <p class="text-sm text-gray-600">Map this MSF to EDM, CIDOC CRM, METS/MODS or Zenodo Metadata and inspect the source evidence.</p>
      </div>
      <button type="button" class="secondary mt-2 sm:mt-0" :aria-expanded="open" aria-controls="advisory-workspace" @click="toggle">
        {{ open ? 'Close advisory mapping' : 'Open advisory mapping' }}
      </button>
    </div>

    <div v-if="open" id="advisory-workspace" class="space-y-5 border-t p-4">
      <p v-if="error" role="alert" class="text-sm text-red-700">{{ error }}</p>
      <p v-if="loading && !overview" role="status" class="text-sm">Loading advisory mapping…</p>
      <button v-if="!overview && !loading" class="secondary" type="button" @click="refresh()">Retry</button>
      <template v-if="overview">
        <form v-if="overview.can_manage" class="space-y-3" @submit.prevent="start">
          <div class="grid gap-3 sm:grid-cols-2">
            <label class="text-sm font-medium">Source contract
              <select v-model="contract" class="input" required @change="model = null">
                <option disabled value="">Choose a source contract</option>
                <option v-for="item in overview.contracts" :key="item.id" :value="item.id">{{ item.label }}</option>
              </select>
            </label>
            <label class="text-sm font-medium">Mapping method
              <select v-model="model" class="input">
                <option :value="null">Verified rules only</option>
                <option v-if="availableModels.includes('e4b')" value="e4b">Rules and Gemma 4 E4B proposals</option>
                <option v-if="availableModels.includes('26b')" value="26b">Rules and Gemma 4 26B proposals</option>
              </select>
            </label>
          </div>
          <p v-if="contract === 'unbound'" class="text-sm text-amber-900">An unregistered worksheet has no verified source bindings. Its target fields will be held.</p>
          <p v-else-if="contract" class="text-sm text-gray-600">Verified rules look up the registered record IDs in their public catalogues.</p>
          <p v-if="model" class="text-sm text-gray-600">The configured HPC-Link compute service receives populated values from these approved columns for eligible rows: {{ sharedColumns.join(', ') }}. Proposals are read-only.</p>
          <p v-else-if="contract && overview.can_compute && !sharedColumns.length" class="text-sm text-gray-600">This contract permits verified rules only.</p>
          <fieldset>
            <legend class="mb-1 text-sm font-medium">Target standards</legend>
            <div class="flex flex-wrap gap-x-4 gap-y-2">
              <label v-for="profile in overview.profiles" :key="profile" class="flex items-center gap-2 text-sm">
                <input v-model="profiles" type="checkbox" :value="profile" class="text-indigo-600" />
                {{ labels[profile] || profile }}
              </label>
            </div>
          </fieldset>
          <button type="submit" class="rounded-md bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
                  :disabled="busy || hasActive || !contract || !profiles.length">Start local mapping</button>
        </form>

        <div class="flex flex-wrap items-end gap-3">
          <label v-if="overview.runs.length" class="min-w-0 flex-1 text-sm font-medium">Run history
            <select class="input" :value="selected" @change="selectRun($event.target.value)">
              <option v-for="item in overview.runs" :key="item.id" :value="item.id">
                {{ displayDate(item.created_at) }} · {{ (item.profiles || []).map(p => labels[p] || p).join(', ') }} · {{ item.status }}
              </option>
            </select>
          </label>
          <p v-else class="flex-1 text-sm text-gray-600">This session has no advisory runs.</p>
          <button type="button" class="secondary" :disabled="busy || loading" @click="refresh()">Refresh</button>
        </div>

        <div v-if="detail" class="space-y-3">
          <div class="rounded-md bg-gray-50 p-3 text-sm">
            <p role="status" class="font-medium">{{ detail.run.status }} · {{ detail.run.phase }} · {{ processed }} of {{ totalRows ?? '…' }} entries mapped</p>
            <p v-if="detail.run.mapping_outcomes" class="mt-1">Local outputs by entry and standard · {{ detail.run.mapping_outcomes.local_ready }} ready, {{ detail.run.mapping_outcomes.partial }} partial, {{ detail.run.mapping_outcomes.held }} held</p>
            <p v-if="detail.run.model_profile && detail.run.proposal_summary" class="mt-1">
              CPU proposals · {{ proposalLabels[detail.run.proposal_summary.state] || detail.run.proposal_summary.state }}.
              {{ detail.run.proposal_summary.suggested }} suggested, {{ detail.run.proposal_summary.abstained }} unresolved by model,
              {{ detail.run.proposal_summary.skipped }} skipped, {{ detail.run.proposal_summary.policy_held ?? 0 }} held by contract, {{ detail.run.proposal_summary.remaining }} outstanding field decisions.
            </p>
            <p v-if="detail.run.proposal_summary?.confirmed_deadlines" class="mt-1">
              Confirmed CPU timeouts · {{ detail.run.proposal_summary.confirmed_deadlines }}.
              Batch limit · {{ detail.run.proposal_summary.batch_limit }} {{ detail.run.proposal_summary.batch_limit === 1 ? 'entry' : 'entries' }}.
            </p>
            <p v-if="detail.run.message" class="mt-1">{{ detail.run.message }}</p>
            <details class="mt-2">
              <summary class="cursor-pointer text-indigo-700">Run provenance</summary>
              <dl class="mt-1 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
                <template v-for="(value, key) in provenance" :key="key"><dt>{{ key }}</dt><dd class="min-w-0 break-all">{{ value }}</dd></template>
              </dl>
            </details>
            <button v-if="!isActive(detail.run)" type="button" class="secondary mt-3"
                    @click="download()">Download evidence manifest</button>
            <button v-if="overview.can_manage && isActive(detail.run)" type="button" :disabled="busy" class="secondary mt-3" @click="cancel">Cancel run</button>
          </div>
          <div v-if="Object.keys(detail.run.coverage || {}).length" class="overflow-x-auto">
            <table class="w-full border-collapse text-right text-sm">
              <caption class="pb-2 text-left font-semibold">Coverage across the run</caption>
              <thead class="bg-gray-50 text-xs font-medium text-gray-700">
                <tr>
                  <th scope="col" rowspan="2" class="p-2 text-left">Standard</th>
                  <th scope="colgroup" colspan="3" class="border-l px-2 py-1 text-center">Entries</th>
                  <th scope="colgroup" colspan="3" class="border-l px-2 py-1 text-center">Fields</th>
                </tr>
                <tr>
                  <th scope="col" class="border-l px-2 py-1">Ready</th><th scope="col">Partial</th><th scope="col" class="px-2">Held</th>
                  <th scope="col" class="border-l px-2 py-1">Verified</th><th scope="col">Omitted</th><th scope="col" class="px-2">Held</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(counts, key) in detail.run.coverage" :key="key" class="border-b border-gray-100">
                  <th scope="row" class="whitespace-nowrap p-2 text-left font-medium">{{ labels[key] || key }}</th>
                  <td class="border-l px-2">{{ counts.local_ready ?? 0 }}</td><td>{{ counts.partial ?? 0 }}</td><td class="px-2">{{ counts.held ?? 0 }}</td>
                  <td class="border-l px-2">{{ counts.verified_fields ?? 0 }}</td><td>{{ counts.omitted_fields ?? 0 }}</td><td class="px-2">{{ counts.held_fields ?? 0 }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <AdvisoryMappingRow v-for="row in detail.rows" :key="selected + '-' + row.position" :row="row" :labels="labels" :can-download="detail.run.status === 'completed'" @download="download" />
          <p v-if="!detail.rows.length" class="text-sm text-gray-600">No row decisions have been recorded.</p>
          <nav v-if="detail.total > pageSize" aria-label="Advisory result pages" class="flex items-center justify-between gap-2 text-sm">
            <button type="button" class="secondary" :disabled="offset === 0 || loading" @click="goToPage(offset - pageSize)">Previous</button>
            <span>Entries {{ offset + 1 }}–{{ Math.min(offset + pageSize, detail.total) }} of {{ detail.total }}</span>
            <button type="button" class="secondary" :disabled="offset + pageSize >= detail.total || loading" @click="goToPage(offset + pageSize)">Next</button>
          </nav>
        </div>
      </template>
    </div>
  </section>
</template>

<script setup>
import { computed, onBeforeUnmount, ref } from 'vue'
import api from '@/services/api'
import AdvisoryMappingRow from './AdvisoryMappingRow.vue'

const props = defineProps({ sessionId: { type: [Number, String], required: true } })
const labels = { edm: 'EDM', crm: 'CIDOC CRM', mods: 'METS/MODS', zenodo: 'Zenodo Metadata' }
const pageSize = 25
const base = '/sessions/' + encodeURIComponent(props.sessionId) + '/advisory'
const quiet = { suppressGlobalError: true }
const open = ref(false)
const overview = ref(null)
const detail = ref(null)
const selected = ref('')
const offset = ref(0)
const contract = ref('')
const profiles = ref([])
const model = ref(null)
const busy = ref(false)
const loading = ref(false)
const error = ref('')
let alive = true
let sequence = 0
let timer
let pendingStart
const isActive = run => ['queued', 'running'].includes(run?.status)
const hasActive = computed(() => overview.value?.runs.some(isActive))
const selectedContract = computed(() => overview.value?.contracts.find(item => item.id === contract.value))
const sharedColumns = computed(() => selectedContract.value?.model_columns ?? [])
const availableModels = computed(() => {
  if (!overview.value?.can_compute || !sharedColumns.value.length || !selectedContract.value?.model_policy_sha256) return []
  return overview.value.model_profiles ?? []
})
const proposalLabels = {
  queued: 'Queued', running: 'In progress', completed: 'Finished', incomplete: 'Incomplete',
  not_needed: 'No eligible unresolved fields', abstained: 'All returned decisions were unresolved',
  policy_held: 'All eligible fields held by contract', skipped: 'All eligible fields skipped', cancelled: 'Cancelled', failed: 'Failed', superseded: 'Source revision changed',
}
const processed = computed(() => detail.value?.run.processed_rows ?? 0)
const totalRows = computed(() => detail.value?.run.total_rows)
const provenance = computed(() => {
  const run = detail.value.run
  return {
    Run: run.id, Contract: run.contract, Method: run.model_profile || 'Verified rules only',
    'Worksheet SHA-256': run.source_sha256, 'Run fingerprint': run.fingerprint,
  }
})
const displayDate = value => value ? new Date(value).toLocaleString() : 'Run'
const runPath = id => base + '/runs/' + encodeURIComponent(id)
const showError = (reason, fallback) => { error.value = reason?.error?.message || reason?.message || fallback }

async function refresh() {
  const current = ++sequence
  clearTimeout(timer)
  loading.value = true
  error.value = ''
  try {
    const { data } = await api.get(base, quiet)
    if (current !== sequence) return
    const previousPolicy = selectedContract.value?.model_policy_sha256
    overview.value = data
    if (model.value && previousPolicy !== selectedContract.value?.model_policy_sha256) {
      model.value = null
      error.value = 'The approved CPU columns changed. Review the current policy before selecting a model.'
    }
    if (!data.contracts.some(item => item.id === contract.value)) {
      contract.value = data.contracts.length === 1 ? data.contracts[0].id : ''
    }
    if (!availableModels.value.includes(model.value)) model.value = null
    if (!data.runs.some(run => run.id === selected.value)) {
      selected.value = data.runs[0]?.id || ''
      offset.value = 0
      detail.value = null
    }
    if (selected.value) {
      const result = await api.get(runPath(selected.value), { ...quiet, params: { offset: offset.value, limit: pageSize } })
      if (current === sequence) detail.value = result.data
    }
  } catch (reason) {
    if (current === sequence) showError(reason, 'Could not load advisory mapping.')
  } finally {
    if (current === sequence) {
      loading.value = false
      if (hasActive.value || isActive(detail.value?.run)) timer = setTimeout(refresh, 5000)
    }
  }
}

function toggle() {
  open.value = !open.value
  if (open.value) {
    refresh()
  } else {
    ++sequence
    clearTimeout(timer)
    loading.value = false
  }
}

function selectRun(id) {
  selected.value = id
  goToPage(0)
}

function goToPage(start) {
  offset.value = start
  detail.value = null
  refresh()
}

async function start() {
  if (busy.value || hasActive.value || !contract.value || !profiles.value.length) return
  const body = { contract: contract.value, profiles: [...profiles.value].sort(), model_profile: model.value }
  if (model.value) body.model_policy_sha256 = selectedContract.value.model_policy_sha256
  const signature = JSON.stringify(body)
  busy.value = true
  error.value = ''
  try {
    if (pendingStart?.signature !== signature) {
      const key = Array.from(crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2, '0')).join('')
      pendingStart = { signature, key }
    }
    const { data } = await api.post(base + '/runs', { ...body, request_key: pendingStart.key }, quiet)
    if (!alive) return
    pendingStart = null
    selected.value = data.id
    offset.value = 0
    detail.value = null
    if (open.value) await refresh()
  } catch (reason) {
    if (alive) showError(reason, 'Could not start mapping.')
  } finally {
    busy.value = false
  }
}

async function cancel() {
  if (busy.value || !isActive(detail.value?.run)) return
  busy.value = true
  try {
    await api.post(runPath(selected.value) + '/cancel', {}, quiet)
    if (open.value && alive) await refresh()
  } catch (reason) {
    if (alive) showError(reason, 'Could not cancel this run.')
  } finally {
    busy.value = false
  }
}

async function download(position, profile) {
  const run = selected.value
  try {
    const asset = profile ? '/rows/' + position + '/' + encodeURIComponent(profile) + '/artifact' : '/manifest'
    const blob = await api.get(runPath(run) + asset, { ...quiet, responseType: 'blob' })
    if (!alive || !open.value || selected.value !== run) return
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    const extension = { crm: 'rdf', edm: 'rdf', mods: 'xml', zenodo: 'json' }[profile]
    link.download = profile ? run + '-' + (position + 1) + '-' + profile + '.' + extension : 'advisory-' + run + '.jsonl'
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  } catch (reason) {
    if (reason instanceof Blob) {
      try { reason = JSON.parse(await reason.text()) } catch { /* The response can also be a plain transport error. */ }
    }
    if (alive) showError(reason, 'Could not download the selected file.')
  }
}

onBeforeUnmount(() => {
  alive = false
  ++sequence
  clearTimeout(timer)
})
</script>

<style scoped>
.secondary { @apply rounded-md border border-gray-300 bg-white px-3 py-1.5 text-sm font-medium text-gray-700 hover:bg-gray-50 disabled:opacity-50; }
.input { @apply mt-1 block w-full rounded-md border border-gray-300 bg-white p-2 text-sm font-normal; }
</style>
