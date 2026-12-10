<template>
  <div class="overflow-hidden border border-slate-200 bg-slate-100">
    <PlaygroundModelViewer
      v-if="previewLoaded && canPreview"
      :src="previewSource"
      :alt="record.title || record.model_preview.filename || '3D model preview'"
      @preview-error="showPreviewError"
    />

    <div
      v-else
      class="relative flex aspect-[4/3] flex-col items-center justify-center bg-slate-900 px-6 text-center text-white"
    >
      <img v-if="record.thumbnail_url && !thumbnailFailed" :src="record.thumbnail_url" alt="" class="absolute inset-0 h-full w-full object-cover opacity-40" @error="thumbnailFailed = true" />
      <div class="relative max-w-md">
        <p class="text-xs font-semibold uppercase tracking-wide text-indigo-200">{{ formatLabel }}</p>
        <h2 class="mt-2 text-xl font-semibold leading-tight">{{ record.title || 'WebHDP record' }}</h2>
        <p class="mt-3 text-sm text-slate-200" :role="previewFailed ? 'status' : undefined">{{ previewMessage }}</p>
        <button
          v-if="canPreview"
          type="button"
          class="mt-5 rounded-md bg-white px-3 py-2 text-sm font-semibold text-slate-950 hover:bg-indigo-50"
          @click="loadPreview"
        >
          {{ previewFailed ? 'Retry 3D preview' : 'Load 3D preview' }}
        </button>
      </div>
    </div>
    <div v-if="canPreview" class="flex flex-wrap items-center gap-4 bg-white px-4 py-3 text-sm">
      <a :href="modelPreview.url" target="_blank" rel="noopener noreferrer" class="font-medium text-indigo-700 underline">Open model file on Zenodo</a>
      <button v-if="previewLoaded" type="button" class="font-medium text-indigo-700 underline" @click="previewLoaded = false">Hide 3D preview</button>
    </div>
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import PlaygroundModelViewer from '@/components/tools/playground/PlaygroundModelViewer.vue'

const props = defineProps({
  record: {
    type: Object,
    required: true,
  },
})

const previewLoaded = ref(false)
const previewFailed = ref(false)
const previewSource = ref('')
const thumbnailFailed = ref(false)
const modelPreview = computed(() => props.record?.model_preview || {})
const canPreview = computed(() => Boolean(modelPreview.value.can_inline_preview && modelPreview.value.url))
const formatLabel = computed(() => {
  if (modelPreview.value.format) return modelPreview.value.format.toUpperCase()
  if (modelPreview.value.is_3d_record) return '3D'
  return 'Public Preview'
})
const previewMessage = computed(() => {
  if (previewFailed.value) return 'This browser could not load the 3D preview. Open the model file on Zenodo or try again.'
  if (canPreview.value) return 'Interactive WebHDP preview is available for this published model.'
  if (props.record.thumbnail_url && !thumbnailFailed.value) return 'Published thumbnail.'
  return 'Interactive preview is unavailable for this public record.'
})

function loadPreview() {
  if (previewFailed.value) {
    // The viewer caches failed loads by URL. Retrying needs a new cache key for the same file.
    const retryUrl = new URL(modelPreview.value.url)
    retryUrl.searchParams.set('webhdp_preview_retry', crypto.randomUUID())
    previewSource.value = retryUrl.href
  } else {
    previewSource.value ||= modelPreview.value.url
  }
  previewFailed.value = false
  previewLoaded.value = true
}

function showPreviewError() {
  previewLoaded.value = false
  previewFailed.value = true
}

watch(
  () => [props.record.zenodo_record_id, modelPreview.value.url, props.record.thumbnail_url],
  () => {
    previewLoaded.value = false
    previewFailed.value = false
    previewSource.value = ''
    thumbnailFailed.value = false
  }
)
</script>
