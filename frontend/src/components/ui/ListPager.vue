<template>
  <nav v-if="pages > 1" class="flex flex-wrap items-center gap-3 text-sm" :aria-label="label">
    <button type="button" class="min-h-11 text-indigo-700 underline disabled:opacity-50" :disabled="page <= 1" @click="$emit('update:page', page - 1)">Previous</button>
    <span aria-live="polite">Page {{ page }} of {{ pages }}</span>
    <button type="button" class="min-h-11 text-indigo-700 underline disabled:opacity-50" :disabled="page >= pages" @click="$emit('update:page', page + 1)">Next</button>
  </nav>
</template>

<script setup>
defineProps({ page: { type: Number, required: true }, pages: { type: Number, required: true }, label: { type: String, required: true } })
defineEmits(['update:page'])
</script>
