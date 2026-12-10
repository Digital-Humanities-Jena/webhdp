<template>
  <section v-if="busy || error || membership?.layout === 'grouped'" class="rounded-xl border border-slate-200 bg-white p-5" aria-label="Deposit entities">
    <h2 class="text-lg font-semibold text-slate-900">Deposit entities</h2>
    <p v-if="busy" class="mt-2 text-sm text-slate-600" role="status">Loading deposit entities…</p>
    <p v-if="error" class="mt-2 text-sm text-rose-700" role="alert">{{ error }}</p>
    <template v-if="membership?.layout === 'grouped'">
      <p class="mt-2 text-sm text-slate-700">{{ membership.title || 'Grouped deposit' }}<span v-if="membership.total != null"> · {{ membership.total }} {{ membership.total === 1 ? 'entity' : 'entities' }}</span><span v-if="activeSearch"> · {{ membership.matched }} matches</span></p>
      <form class="mt-3 flex flex-wrap items-end gap-3" @submit.prevent="search">
        <label class="min-w-0 flex-1 text-sm font-medium">
          Find an entity
          <input v-model="query" type="search" maxlength="512" class="mt-1 block w-full rounded-md border border-slate-300 p-2" placeholder="Identifier, title or source path" />
        </label>
        <button type="submit" class="min-h-11 text-sm text-indigo-700 underline disabled:opacity-50" :disabled="busy">Search</button>
      </form>
      <p v-if="!membership.entities?.length" class="mt-3 text-sm text-slate-600">No matching entities on this page.</p>
      <ul class="mt-3 divide-y divide-slate-200">
        <li v-for="entity in membership.entities" :key="entity.entity_key" class="py-2">
          <details>
            <summary class="cursor-pointer break-words text-sm">{{ entity.title || entity.source_path }}</summary>
            <dl class="mt-2 space-y-1 break-all text-xs text-slate-700">
              <dt class="font-medium">Entity identifier</dt><dd>{{ entity.entity_key }}</dd>
              <dt class="font-medium">Source path</dt><dd>{{ entity.source_path }}</dd>
            </dl>
            <ul v-if="entity.files?.length" class="mt-2 space-y-1">
              <li v-for="file in entity.files" :key="file.file_id" class="break-all text-xs">{{ file.deposit_key || file.filename }} <span v-if="file.member_path"> / {{ file.member_path }}</span> <span v-if="file.file_purpose" class="text-slate-500">· {{ file.file_purpose }}</span></li>
            </ul>
          </details>
        </li>
      </ul>
    </template>
    <nav v-if="membership?.page > 1 || membership?.has_more" class="mt-3 flex gap-3 border-t border-slate-200 pt-3 text-sm" aria-label="Deposit entity pages">
      <button type="button" class="text-indigo-700 underline disabled:opacity-50" :disabled="busy || membership.page <= 1" @click="load(membership.page - 1)">Previous</button>
      <span aria-live="polite">Page {{ membership.page }}</span>
      <button type="button" class="text-indigo-700 underline disabled:opacity-50" :disabled="busy || !membership.has_more" @click="load(membership.page + 1)">Next</button>
    </nav>
    <button v-if="error" type="button" class="mt-2 text-sm text-indigo-700 underline" @click="retry">Retry</button>
  </section>
</template>

<script setup>
import { onBeforeUnmount, ref, watch } from 'vue'
import api from '@/services/api'

const props = defineProps({ endpoint: { type: String, required: true } })
const membership = ref(null)
const error = ref('')
const busy = ref(false)
const query = ref('')
const activeSearch = ref('')
let controller
let lastRequest

async function load(page, term = activeSearch.value) {
  lastRequest = { page, term }
  controller?.abort()
  const request = new AbortController()
  controller = request
  busy.value = true
  error.value = ''
  try {
    const response = await api.get(`${props.endpoint}/entities`, { params: { page, q: term || undefined }, signal: request.signal, suppressGlobalError: true })
    if (!request.signal.aborted) {
      membership.value = response.data
      activeSearch.value = term
    }
  } catch {
    if (!request.signal.aborted) error.value = 'Deposit membership is unavailable.'
  } finally {
    if (!request.signal.aborted) busy.value = false
  }
}

function search() {
  load(1, query.value.trim())
}

function retry() {
  load(lastRequest.page, lastRequest.term)
}

watch(() => props.endpoint, () => {
  membership.value = null
  query.value = ''
  activeSearch.value = ''
  load(1)
}, { immediate: true })

onBeforeUnmount(() => controller?.abort())
</script>
