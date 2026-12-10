<template>
  <div class="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1">
    <a v-if="asset.download" :href="asset.download" target="_blank" rel="noopener noreferrer" class="text-indigo-700 underline">{{ asset.member ? 'Open archive member on Zenodo' : 'Open file on Zenodo' }}</a>
    <a v-if="asset.preview" :href="asset.preview" target="_blank" rel="noopener noreferrer" class="text-indigo-700 underline">Preview on Zenodo</a>
    <button v-if="asset.download_asset && download" type="button" class="text-indigo-700 underline disabled:opacity-50" :disabled="busy" @click="download(asset.download_asset, asset.key)">{{ busy ? 'Checking file…' : 'Download staged file' }}</button>
    <a v-if="asset.fallback?.download" :href="asset.fallback.download" target="_blank" rel="noopener noreferrer" class="text-indigo-700 underline">Download archive from Zenodo</a>
    <button v-if="asset.fallback?.asset && download" type="button" class="text-indigo-700 underline disabled:opacity-50" :disabled="busy" @click="download(asset.fallback.asset, asset.key)">{{ busy ? 'Checking archive…' : 'Download staged archive' }}</button>
  </div>
  <p v-if="asset.fallback?.memberPath" class="mt-1 break-all text-xs text-slate-600">Path inside archive <code>{{ asset.fallback.memberPath }}</code><span v-if="asset.fallback.archiveBytes != null"> · {{ formattedBytes(asset.fallback.archiveBytes) }} archive</span></p>
  <p v-if="asset.media_type || asset.bytes != null" class="mt-1 break-all text-xs text-slate-600">{{ asset.media_type }}<span v-if="asset.bytes != null">{{ asset.media_type ? ' · ' : '' }}{{ formattedBytes(asset.bytes) }}</span></p>
  <details v-if="asset.sha256" class="mt-1 text-xs text-slate-600">
    <summary class="cursor-pointer">Declared SHA-256</summary>
    <code class="mt-1 block break-all">{{ asset.sha256 }}</code>
  </details>
</template>

<script setup>
defineProps({ asset: { type: Object, required: true }, download: Function, busy: Boolean })

const formattedBytes = (value) => `${String(value).replace(/\B(?=(\d{3})+(?!\d))/g, ',')} bytes`
</script>
