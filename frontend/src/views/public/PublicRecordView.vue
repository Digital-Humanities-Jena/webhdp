<template>
  <main class="min-h-screen bg-slate-50 text-slate-900">
    <section class="border-b border-slate-200 bg-white">
      <div class="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-4 py-5 sm:px-6 lg:px-8">
        <router-link to="/" class="text-lg font-semibold tracking-tight text-slate-950">WebHDP</router-link>
        <div class="flex flex-wrap items-center gap-4">
          <LegalLinks />
          <a
            v-if="record?.zenodo_url"
            :href="record.zenodo_url"
            target="_blank"
            rel="noopener noreferrer"
            class="rounded-md bg-indigo-600 px-3 py-2 text-sm font-semibold text-white hover:bg-indigo-700"
          >
            Open on Zenodo
          </a>
        </div>
      </div>
    </section>

    <LoadingSpinner v-if="loading" size="lg" text="Loading public record..." />

    <section v-else-if="error" class="mx-auto max-w-3xl px-4 py-16 sm:px-6 lg:px-8">
      <div class="border border-rose-200 bg-white p-6">
        <h1 class="text-xl font-semibold text-rose-800">Record unavailable</h1>
        <p class="mt-2 text-sm text-slate-600">{{ error }}</p>
        <button type="button" class="mt-4 font-medium text-indigo-700 underline" @click="loadRecord">Try again</button>
      </div>
    </section>

    <template v-else-if="record">
      <section class="bg-white">
        <div class="mx-auto grid max-w-6xl grid-cols-1 gap-8 px-4 py-8 sm:px-6 lg:grid-cols-[minmax(0,1.15fr)_minmax(320px,0.85fr)] lg:px-8">
          <div class="min-w-0">
            <p class="text-xs font-semibold uppercase tracking-wide text-indigo-700">
              {{ record.environment === 'sandbox' ? 'Zenodo Sandbox' : 'Zenodo' }} record
            </p>
            <h1 class="mt-3 max-w-4xl text-3xl font-bold leading-tight text-slate-950 sm:text-4xl">
              {{ record.title }}
            </h1>
            <p v-if="creatorLabel" class="mt-3 text-base text-slate-700">{{ creatorLabel }}</p>
            <dl class="mt-6 grid grid-cols-1 gap-4 text-sm sm:grid-cols-2">
              <div v-if="record.doi">
                <dt class="font-medium text-slate-500">DOI</dt>
                <dd class="mt-1 break-all text-slate-900">{{ record.doi }}</dd>
              </div>
              <div v-if="record.publication_date">
                <dt class="font-medium text-slate-500">Publication Date</dt>
                <dd class="mt-1 text-slate-900">{{ record.publication_date }}</dd>
              </div>
              <div>
                <dt class="font-medium text-slate-500">Public files</dt>
                <dd class="mt-1 text-slate-900">{{ record.files_restricted ? 'Restricted' : record.file_count || 0 }}</dd>
              </div>
              <div>
                <dt class="font-medium text-slate-500">Record ID</dt>
                <dd class="mt-1 text-slate-900">{{ record.zenodo_record_id }}</dd>
              </div>
            </dl>
          </div>

          <div class="min-w-0">
            <PublicRecordPreview :record="record" />
          </div>
        </div>
      </section>

      <div class="mx-auto max-w-6xl px-4 pt-6 sm:px-6 lg:px-8">
        <DepositManifestPanel :source-key="manifestKey" :load-manifest="loadManifest">
          <a href="#public-files" class="mt-3 inline-block text-sm font-medium text-indigo-700 underline">Browse record files</a>
        </DepositManifestPanel>
        <section id="public-files" aria-labelledby="public-files-heading" class="mt-6 rounded-xl border border-slate-200 bg-white p-5">
          <h2 id="public-files-heading" class="text-lg font-semibold">Record files</h2>
          <p v-if="record.files_restricted" class="mt-2 text-sm text-slate-600">File access is restricted. Open the record on Zenodo for access information.</p>
          <p v-else-if="!record.files?.length" class="mt-2 text-sm text-slate-600">This edition has no public files in its inventory.</p>
          <ul v-else class="mt-2 divide-y divide-slate-200">
            <li v-for="file in visibleFiles" :key="file.filename" class="flex flex-wrap items-baseline gap-x-4 gap-y-1 py-2 text-sm">
              <a :href="file.download_url" :aria-label="`Open ${file.filename} on Zenodo`" target="_blank" rel="noopener noreferrer" class="min-w-0 break-all font-medium text-indigo-700 underline">{{ file.filename }}</a>
              <span v-if="Number.isFinite(file.size)" class="text-slate-600">{{ file.size.toLocaleString() }} bytes</span>
            </li>
          </ul>
          <nav v-if="filePages > 1" aria-label="Record file pages" class="mt-3 flex flex-wrap items-center gap-3 text-sm">
            <button type="button" :disabled="filePage <= 1" class="text-indigo-700 underline disabled:opacity-50" @click="filePage--">Previous</button>
            <span aria-live="polite">Page {{ filePage }} of {{ filePages }}</span>
            <button type="button" :disabled="filePage >= filePages" class="text-indigo-700 underline disabled:opacity-50" @click="filePage++">Next</button>
          </nav>
        </section>
      </div>

      <section class="mx-auto max-w-6xl px-4 py-8 sm:px-6 lg:px-8">
        <div class="grid grid-cols-1 gap-6 lg:grid-cols-[minmax(0,1fr)_320px]">
          <div v-if="plainDescription" class="border border-slate-200 bg-white p-5">
            <h2 class="text-sm font-semibold uppercase tracking-wide text-slate-500">Description</h2>
            <p class="mt-3 whitespace-pre-line text-sm leading-6 text-slate-700">{{ plainDescription }}</p>
          </div>

          <aside v-if="record.oembed_url" class="border border-slate-200 bg-white p-5">
            <h2 class="text-sm font-semibold uppercase tracking-wide text-slate-500">Embed</h2>
            <p class="mt-3 text-sm text-slate-700">This public record exposes an oEmbed profile for rich embeds.</p>
            <a :href="record.oembed_url" class="mt-4 block break-all text-sm font-medium text-indigo-700 hover:text-indigo-900">
              {{ record.oembed_url }}
            </a>
          </aside>
        </div>
      </section>
    </template>
  </main>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import DepositManifestPanel from '@/components/deposits/DepositManifestPanel.vue'
import LoadingSpinner from '@/components/ui/LoadingSpinner.vue'
import publicRecordService, { publicOembedUrl } from '@/services/publicRecord.service.js'
import PublicRecordPreview from '@/views/public/PublicRecordPreview.vue'
import LegalLinks from '@/components/legal/LegalLinks.vue'

const route = useRoute()
const loading = ref(true)
const error = ref('')
const record = ref(null)
const filePage = ref(1)
const filePageSize = 25
let discoveryLink = null
let recordRequest

const creatorLabel = computed(() => (record.value?.creators || []).join(', '))
const plainDescription = computed(() => stripHtml(record.value?.description || ''))
const manifestKey = computed(() => `${route.params.environment}/${route.params.zenodoRecordId}`)
const loadManifest = (params, signal) => publicRecordService.getManifest(route.params.environment, route.params.zenodoRecordId, params, signal)
const filePages = computed(() => Math.ceil((record.value?.files?.length || 0) / filePageSize))
const visibleFiles = computed(() => (record.value?.files || []).slice((filePage.value - 1) * filePageSize, filePage.value * filePageSize))

function stripHtml(value) {
  if (typeof document === 'undefined') return String(value || '').replace(/<[^>]+>/g, ' ').trim()
  const element = document.createElement('template')
  element.innerHTML = String(value || '').replace(/<\/(?:p|li|h[1-6])\s*>|<br\s*\/?>/gi, '\n')
  return element.content.textContent.trim()
}

function setDiscoveryLink(oembedUrl) {
  if (typeof document === 'undefined' || !oembedUrl) return
  discoveryLink = document.createElement('link')
  discoveryLink.rel = 'alternate'
  discoveryLink.type = 'application/json+oembed'
  discoveryLink.href = oembedUrl
  discoveryLink.title = 'WebHDP oEmbed profile'
  document.head.appendChild(discoveryLink)
}

async function loadRecord() {
  recordRequest?.abort()
  const request = new AbortController()
  recordRequest = request
  discoveryLink?.remove()
  discoveryLink = null
  loading.value = true
  error.value = ''
  record.value = null
  filePage.value = 1
  document.title = 'Public record | WebHDP'
  try {
    const response = await publicRecordService.getRecord(route.params.environment, route.params.zenodoRecordId, request.signal)
    if (request.signal.aborted) return
    if (!response.data?.title) throw new Error('Public record details are missing.')
    const discoveredUrl = response.data.public_url ? publicOembedUrl(response.data.public_url) : ''
    record.value = { ...response.data, oembed_url: discoveredUrl }
    setDiscoveryLink(discoveredUrl)
    document.title = `${record.value.title} | WebHDP`
  } catch (err) {
    if (!request.signal.aborted) error.value = err.response?.status === 404
      ? 'This record is unavailable or has no public edition. Check the Zenodo record ID and environment.'
      : 'The public record could not be loaded. Try again.'
  } finally {
    if (!request.signal.aborted) loading.value = false
  }
}

watch(manifestKey, loadRecord, { immediate: true })

onBeforeUnmount(() => {
  recordRequest?.abort()
  discoveryLink?.remove()
  discoveryLink = null
})
</script>
