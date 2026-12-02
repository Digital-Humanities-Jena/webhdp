<template>
  <section class="rounded-lg border border-slate-200 bg-slate-50 p-4" aria-label="Deposit layout" :aria-busy="loading || saving">
    <h3 class="text-sm font-semibold text-slate-900">Deposit layout</h3>
    <p v-if="loading" class="mt-2 text-sm text-slate-600" role="status">Loading the saved layout…</p>
    <fieldset v-if="saved" class="mt-3 space-y-3" :disabled="disabled || saving">
      <legend class="sr-only">Choose how selected entities form deposits</legend>
      <label class="block text-sm">
        <input v-model="draft.layout" type="radio" value="per_entity" class="mr-2 align-middle" />
        <span class="font-medium">One deposit per entity</span>
      </label>
      <label class="block text-sm">
        <input v-model="draft.layout" type="radio" value="grouped" class="mr-2 align-middle" />
        <span class="font-medium">Group entities in campaign deposits</span>
      </label>
      <div v-if="draft.layout === 'grouped'" class="space-y-3 rounded-md border border-slate-200 bg-white p-3">
        <label class="block text-sm">
          <span class="font-medium">Campaign title</span>
          <input v-model.trim="draft.title" type="text" maxlength="500" class="mt-1 block w-full rounded-md border border-slate-300 p-2" />
        </label>
        <p v-if="!draft.groups.length" class="text-xs text-slate-600">{{ files.length }} selected {{ files.length === 1 ? 'entity' : 'entities' }} in one deposit.</p>
        <details v-if="sourcePaths.length" class="text-sm">
          <summary class="cursor-pointer">Selected source paths</summary>
          <ul class="mt-2 max-h-40 space-y-1 overflow-auto break-all text-xs">
            <li v-for="source in visiblePaths" :key="source"><code>{{ source }}</code></li>
          </ul>
          <ListPager v-model:page="sourcePathsPage" :pages="sourcePathsPages" label="Selected source path pages" />
        </details>
        <div v-for="(group, index) in draft.groups" :key="group.key" class="space-y-2 border-t border-slate-200 pt-2">
          <label class="block text-sm">
            <span class="font-medium">Deposit title</span>
            <input v-model.trim="group.title" type="text" maxlength="500" class="mt-1 block w-full rounded-md border border-slate-300 p-2" />
          </label>
          <label class="block text-sm">
            <span class="font-medium">Source paths, one per line</span>
            <textarea v-model="group.paths" rows="3" class="mt-1 block w-full rounded-md border border-slate-300 p-2 font-mono text-xs" />
          </label>
          <button type="button" class="text-sm text-indigo-700 underline" @click="draft.groups.splice(index, 1)">Remove deposit group</button>
        </div>
        <button type="button" class="text-sm text-indigo-700 underline" @click="addGroup">{{ draft.groups.length ? 'Add another deposit group' : 'Assign sources to separate groups' }}</button>
      </div>
      <div v-if="dirty" class="flex flex-wrap gap-3">
        <button type="button" class="min-h-11 rounded-md border border-indigo-300 px-3 text-sm font-medium text-indigo-700" @click="save">Save deposit layout</button>
        <button type="button" class="min-h-11 text-sm text-indigo-700 underline" @click="restoreSaved">Discard layout changes</button>
      </div>
      <p v-else class="text-xs text-slate-600">Saved for this session.</p>
    </fieldset>
    <p v-if="error" class="mt-2 text-sm text-rose-700" role="alert">{{ error }}</p>
    <button v-if="!saved && !loading" type="button" class="mt-2 text-sm text-indigo-700 underline" @click="load">Reload layout</button>
  </section>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import api from '@/services/api'
import ListPager from '@/components/ui/ListPager.vue'

const props = defineProps({ sessionId: { type: [Number, String], required: true }, files: { type: Array, default: () => [] }, disabled: Boolean })
const emit = defineEmits(['state'])
const emptyLayout = () => ({ layout: 'per_entity', title: '', groups: [] })
const saved = ref(null)
const draft = ref(emptyLayout())
const loading = ref(false)
const saving = ref(false)
const error = ref('')
let controller
let nextGroupKey = 1

const endpoint = () => `/sessions/${encodeURIComponent(props.sessionId)}/deposit-layout`
function isProjectRelative(path) {
  if (typeof path !== 'string' || path.includes('\\')) return false
  const parts = path.split('/')
  return !parts[0].includes(':') && parts.every(part => part && !['.', '..'].includes(part))
}
const sourcePaths = computed(() => [...new Set(props.files
  .map(file => file.relative_path || file.path || file.name)
  .filter(isProjectRelative))])
const sourcePathsPage = ref(1)
const sourcePathsPageSize = 25
const sourcePathsPages = computed(() => Math.ceil(sourcePaths.value.length / sourcePathsPageSize))
const visiblePaths = computed(() => sourcePaths.value.slice((sourcePathsPage.value - 1) * sourcePathsPageSize, sourcePathsPage.value * sourcePathsPageSize))
watch(sourcePaths, () => { sourcePathsPage.value = 1 })
const normalized = computed(() => draft.value.layout === 'grouped' ? {
  layout: 'grouped',
  title: draft.value.title || '',
  groups: draft.value.groups.map(group => ({
    key: group.key,
    title: group.title,
    entity_paths: group.paths.split(/\r?\n/).filter(path => path.trim()),
  })),
} : emptyLayout())
const dirty = computed(() => Boolean(saved.value && JSON.stringify(normalized.value) !== JSON.stringify(saved.value)))

function setLayout(value) {
  if (!['per_entity', 'grouped'].includes(value?.layout)) throw new Error('Deposit layout is unavailable.')
  saved.value = {
    layout: value.layout, title: value.title || '',
    groups: (value.groups || []).map(group => ({ key: group.key, title: group.title, entity_paths: group.entity_paths || [] })),
  }
  restoreSaved()
}

function restoreSaved() {
  error.value = ''
  draft.value = {
    ...saved.value,
    groups: saved.value.groups.map(group => ({ key: group.key, title: group.title, paths: group.entity_paths.join('\n') })),
  }
}

function addGroup() {
  while (draft.value.groups.some(group => group.key === `group-${nextGroupKey}`)) nextGroupKey++
  draft.value.groups.push({ key: `group-${nextGroupKey++}`, title: '', paths: '' })
}

async function load() {
  controller?.abort()
  const request = new AbortController()
  controller = request
  saved.value = null
  draft.value = emptyLayout()
  error.value = ''
  loading.value = true
  saving.value = false
  try {
    const response = await api.get(endpoint(), { signal: request.signal, suppressGlobalError: true })
    if (!request.signal.aborted) setLayout(response.data)
  } catch {
    if (!request.signal.aborted) error.value = 'The saved deposit layout could not be loaded.'
  } finally {
    if (!request.signal.aborted) loading.value = false
  }
}

async function save() {
  error.value = ''
  const requested = normalized.value
  if (requested.layout === 'grouped' && ((!requested.groups.length && !requested.title) || requested.groups.some(group => !group.title || !group.entity_paths.length))) {
    error.value = 'Enter a title for the combined deposit, or a title and source paths for each group.'
    return
  }
  const request = new AbortController()
  controller = request
  saving.value = true
  try {
    const response = await api.put(endpoint(), requested, { signal: request.signal, suppressGlobalError: true })
    if (!request.signal.aborted) setLayout(response.data)
  } catch (failure) {
    if (!request.signal.aborted) error.value = failure?.error?.message || 'The deposit layout could not be saved.'
  } finally {
    if (!request.signal.aborted) saving.value = false
  }
}

watch(() => props.sessionId, load, { immediate: true })
watch([saved, dirty, saving], () => emit('state', { layout: saved.value, dirty: dirty.value, saving: saving.value }))
onBeforeUnmount(() => controller?.abort())
</script>
