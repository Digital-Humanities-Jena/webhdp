<template>
  <section class="rounded-xl border border-slate-200 bg-white p-5" aria-label="Heritage Deposit Manifest">
    <div class="flex flex-wrap items-start justify-between gap-3">
      <div>
        <h2 class="text-lg font-semibold text-slate-900">Heritage Deposit Manifest</h2>
        <p class="mt-1 text-sm text-slate-600">Find individual renditions, required files and paths inside archives.</p>
      </div>
      <button type="button" class="min-h-11 rounded-md border border-slate-300 px-3 text-sm font-medium text-indigo-700 disabled:opacity-50" :disabled="busy" @click="loadList(1)">{{ result ? 'Refresh manifest' : 'Discover renditions' }}</button>
    </div>

    <p v-if="busy || error || statusMessage" class="mt-3 text-sm" :class="error ? 'text-rose-700' : 'text-slate-700'" :role="error ? 'alert' : 'status'">{{ busy ? 'Checking manifest…' : error || statusMessage }}</p>
    <template v-if="result?.status === 'available'">
      <div class="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
        <a v-if="result.descriptor_url" :href="result.descriptor_url" target="_blank" rel="noopener noreferrer" class="text-indigo-700 underline">Open root manifest on Zenodo</a>
        <button v-if="result.descriptor_asset && downloadAsset" type="button" class="text-indigo-700 underline disabled:opacity-50" :disabled="downloading" @click="download(result.descriptor_asset)">Download verified root manifest</button>
        <p class="text-xs text-slate-600">Profile {{ result.profile }}<span v-if="result.stage === 'draft_verified'"> · Zenodo draft inventory verified</span><span v-else-if="result.descriptor_url"> · Public descriptor verified</span></p>
      </div>
      <p v-if="result.descriptor_url" class="mt-2 text-xs text-slate-600">The file links use this Zenodo edition. Open a file to confirm access, and use the declared checksum to check the downloaded bytes.</p>
      <p v-if="downloadError" role="alert" class="mt-2 text-sm text-rose-700">{{ downloadError }}</p>

      <div v-if="result.collection_indexes?.length" class="mt-4 border-t border-slate-200 pt-3">
        <h3 class="text-sm font-semibold">Collection indexes</h3>
        <ul class="mt-2 space-y-3">
          <li v-for="index in result.collection_indexes" :key="index.id" class="break-all text-sm">
            <span>{{ index.key }}</span>
            <ManifestAssetAccess :asset="index" :download="downloadAsset ? download : undefined" :busy="downloading" />
          </li>
        </ul>
      </div>

      <div v-if="selectedId" class="mt-4 border-t border-slate-200 pt-3">
        <button type="button" class="text-sm text-indigo-700 underline" :disabled="busy" @click="backToList">Back to renditions</button>
        <p v-if="!busy && !selection" class="mt-3 text-sm text-slate-700">This rendition is unavailable for the current edition.</p>
        <template v-if="selection">
          <h3 class="mt-3 break-words font-semibold">{{ selection.name }}</h3>
          <p class="text-sm text-slate-600">{{ selection.subject }} · {{ selection.type }}</p>
          <p class="mt-3 text-sm font-medium">Entry file</p>
          <p class="break-all text-sm">{{ selection.entry.name }}</p>
          <ManifestAssetAccess :asset="selection.entry" :download="downloadAsset ? download : undefined" :busy="downloading" />
          <p v-if="selection.dependency_access === 'incomplete'" class="mt-3 text-sm font-medium text-amber-800">Some related files are unavailable through this view.</p>
          <details v-if="selection.declared?.conformsTo?.length || selection.declared?.vocabularies?.length || selection.declared?.inLanguage?.length || selection.declared?.properties?.length" class="mt-3 text-sm">
            <summary class="cursor-pointer">Declared metadata</summary>
            <dl class="mt-2 space-y-1 break-all text-xs text-slate-700">
              <template v-if="selection.declared.conformsTo?.length"><dt class="font-medium">Standards</dt><dd v-for="iri in selection.declared.conformsTo" :key="iri">{{ iri }}</dd></template>
              <template v-if="selection.declared.vocabularies?.length"><dt class="font-medium">Vocabularies</dt><dd v-for="iri in selection.declared.vocabularies" :key="iri">{{ iri }}</dd></template>
              <template v-if="selection.declared.inLanguage?.length"><dt class="font-medium">Languages</dt><dd>{{ selection.declared.inLanguage.join(', ') }}</dd></template>
              <div v-for="(property, index) in selection.declared.properties" :key="index"><dt class="font-medium">{{ property.name || property.propertyID }}</dt><dd>{{ property.value }} {{ property.unitText }}</dd></div>
            </dl>
          </details>
          <ul v-if="selection.assets?.length" class="mt-3 divide-y divide-slate-200 border-t border-slate-200">
            <li v-for="asset in selection.assets" :key="asset.id" class="py-2 text-sm">
              <span class="break-all font-medium">{{ asset.name }}</span><span class="ml-2 text-xs text-slate-600">{{ asset.role === 'dependency' ? 'Required file' : 'Supporting file' }}</span>
              <ManifestAssetAccess :asset="asset" :download="downloadAsset ? download : undefined" :busy="downloading" />
            </li>
          </ul>
        </template>
      </div>

      <div v-else class="mt-4 border-t border-slate-200 pt-3">
        <ul v-if="result.representations?.length" class="divide-y divide-slate-200">
          <li v-for="rendition in result.representations" :key="rendition.id" class="py-2 text-sm">
            <button type="button" class="break-words text-left font-semibold text-indigo-700 underline" :disabled="busy" @click="loadSelection(rendition.id, 1)">{{ rendition.name }}</button>
            <p class="mt-1 break-words text-xs text-slate-600">{{ rendition.subject }} · {{ rendition.type }} · {{ rendition.entry.media_type }}<span v-if="rendition.primary"> · Primary</span></p>
          </li>
        </ul>
        <p v-else class="text-sm text-slate-600">No accessible renditions were found on this page.</p>
      </div>

      <nav v-if="currentPage > 1 || hasMore" class="mt-3 flex flex-wrap items-center gap-3 border-t border-slate-200 pt-3 text-sm" aria-label="Manifest pages">
        <button type="button" class="text-indigo-700 underline disabled:opacity-50" :disabled="busy || currentPage <= 1" @click="movePage(-1)">Previous</button>
        <span aria-live="polite">Page {{ currentPage }}</span>
        <button type="button" class="text-indigo-700 underline disabled:opacity-50" :disabled="busy || !hasMore" @click="movePage(1)">Next</button>
      </nav>
    </template>
    <slot />
  </section>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import ManifestAssetAccess from './ManifestAssetAccess.vue'

const props = defineProps({
  loadManifest: { type: Function, required: true },
  downloadAsset: Function,
  eager: Boolean,
  sourceKey: { type: String, required: true },
})
const result = ref(null)
const selection = ref(null)
const selectedId = ref('')
const selectionPage = ref(1)
const busy = ref(false)
const error = ref('')
const downloading = ref(false)
const downloadError = ref('')
let controller
let downloadController

const currentPage = computed(() => selectedId.value ? selectionPage.value : result.value?.page || 1)
const hasMore = computed(() => selectedId.value ? selection.value?.has_more : result.value?.has_more)
const statusMessage = computed(() => ({
  pending: 'Awaiting a verified Zenodo draft manifest.',
  not_present: 'No Heritage Deposit Manifest was found for this edition.',
  unavailable: 'The manifest is unavailable. Use the record inventory or try again later.',
  invalid: 'The manifest failed validation. Use the record inventory to inspect the available files.',
})[result.value?.status] || '')

watch(() => props.sourceKey, () => {
  controller?.abort()
  downloadController?.abort()
  result.value = null
  selection.value = null
  selectedId.value = ''
  error.value = ''
  busy.value = false
  downloading.value = false
  downloadError.value = ''
  if (props.eager) loadList(1)
}, { immediate: true })

onBeforeUnmount(() => {
  controller?.abort()
  downloadController?.abort()
})

async function request(params, update) {
  controller?.abort()
  const request = new AbortController()
  controller = request
  busy.value = true
  error.value = ''
  try {
    const payload = await props.loadManifest(params, request.signal)
    if (!request.signal.aborted) {
      if (!payload?.data?.status) throw new Error('Manifest status is missing.')
      update(payload.data)
    }
  } catch {
    if (!request.signal.aborted) {
      error.value = result.value ? 'The manifest could not be updated. Retry the action or use the information already loaded.' : 'The manifest could not be loaded. Try again.'
    }
  } finally {
    if (!request.signal.aborted) busy.value = false
  }
}

function loadList(page) {
  return request({ page }, value => {
    backToList()
    result.value = value
  })
}

function loadSelection(id, page) {
  return request({ page, representation: id }, value => {
    if (value?.status !== 'available') {
      backToList()
      result.value = value
      return
    }
    selectedId.value = id
    selectionPage.value = value.page || page
    selection.value = value.representation
  })
}

function backToList() {
  selection.value = null
  selectedId.value = ''
  downloadError.value = ''
}

function movePage(delta) {
  const page = currentPage.value + delta
  return selectedId.value ? loadSelection(selectedId.value, page) : loadList(page)
}

async function download(id) {
  const request = new AbortController()
  downloadController?.abort()
  downloadController = request
  downloading.value = true
  downloadError.value = ''
  try {
    await props.downloadAsset(id, request.signal)
  } catch {
    if (!request.signal.aborted) downloadError.value = 'The staged file is unavailable or has changed after verification.'
  } finally {
    if (!request.signal.aborted) downloading.value = false
  }
}
</script>
