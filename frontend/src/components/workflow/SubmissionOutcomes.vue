<template>
  <section v-if="outcomes?.records?.length" aria-label="Record results" class="text-left space-y-3" data-testid="submission-outcomes">
    <p class="text-sm text-slate-700"><span v-if="hasGroups">{{ outcomes.summary.total }} entities · {{ deposits.length }} {{ deposits.length === 1 ? 'deposit' : 'deposits' }} · </span>{{ outcomes.summary.completed }} completed · {{ outcomes.summary.needs_attention }} need attention · {{ outcomes.summary.drafts }} drafts · {{ outcomes.summary.published }} published</p>
    <p class="text-xs text-slate-500">Processing and publication are separate. Review generated files and metadata before publishing a draft.</p>
    <RouterLink v-if="outcomes.can_recover && canEdit" :to="outcomes.recovery_route" class="inline-flex min-h-11 items-center text-sm font-semibold text-indigo-700 underline">Review and continue failed work</RouterLink>
    <div v-for="deposit in visibleDeposits" :key="deposit.id" class="rounded-lg border border-slate-200 px-3 py-2">
      <div v-if="deposit.grouped" class="mb-2 flex flex-wrap items-center justify-between gap-2">
        <p class="text-sm font-semibold text-slate-900">{{ deposit.title }} <span class="font-normal text-slate-700">· {{ deposit.records.length }} {{ deposit.records.length === 1 ? 'entity' : 'entities' }} · {{ deposit.publicationStatus }}</span></p>
        <RouterLink :to="deposit.route" class="text-sm text-indigo-700 underline">View deposit {{ deposit.id }}</RouterLink>
      </div>
      <details v-for="record in visibleEntities(deposit)" :key="record.entity_key || record.file_path || record.record_id" :open="record.status === 'needs_attention'" class="py-1">
        <summary class="cursor-pointer break-words text-sm text-slate-800">{{ record.filename }} · {{ record.status === 'needs_attention' ? 'Needs attention' : 'Processing completed' }}<span v-if="!deposit.grouped"> · {{ record.publication_status }}</span></summary>
        <p v-if="record.entity_key" class="mt-2 break-all text-xs text-slate-700">Entity {{ record.entity_key }}</p>
        <p v-if="record.issue" class="mt-2 text-sm text-rose-800">{{ record.issue }}</p>
        <ul class="mt-2 space-y-1 text-xs text-slate-700">
          <li v-for="step in record.steps" :key="step.id">{{ step.name }}: {{ step.status.replaceAll('_', ' ') }}{{ step.reused ? ' (verified output reused)' : '' }}<span v-if="step.issue"> — {{ step.issue }}</span></li>
          <li v-for="(warning, index) in record.warnings" :key="`warning-${index}`" class="text-amber-800">{{ typeof warning === 'string' ? warning : warning.message }}</li>
        </ul>
        <RouterLink :to="!canEdit && record.next_action.route.includes('recoverRunId') ? record.record_route : record.next_action.route" class="inline-flex min-h-11 items-center text-sm text-indigo-700 underline">{{ !canEdit && record.next_action.route.includes('recoverRunId') ? 'Review record issues' : record.next_action.label }}</RouterLink>
      </details>
      <ListPager :page="entityPages[deposit.id] || 1" :pages="pageCount(deposit.records.length)" :label="`Pages for ${deposit.title}`" @update:page="entityPages[deposit.id] = $event" />
    </div>
    <ListPager v-model:page="currentPage" :pages="pageCount(deposits.length)" label="Deposit result pages" />
  </section>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import ListPager from '@/components/ui/ListPager.vue'

const props = defineProps({ outcomes: Object, canEdit: { type: Boolean, default: true } })
const deposits = computed(() => {
  const groups = new Map()
  for (const record of props.outcomes?.records || []) {
    if (!groups.has(record.record_id)) {
      groups.set(record.record_id, {
        id: record.record_id,
        grouped: Boolean(record.group_key),
        title: record.group_title || record.title || `Deposit ${record.record_id}`,
        route: record.record_route,
        publicationStatus: record.publication_status,
        records: [],
      })
    }
    const group = groups.get(record.record_id)
    group.records.push(record)
    if (group.records.length > 1) group.grouped = true
  }
  return [...groups.values()]
})
const hasGroups = computed(() => deposits.value.some(deposit => deposit.grouped))
const pageSize = 20
const currentPage = ref(1)
const entityPages = ref({})
const pageCount = (length) => Math.ceil(length / pageSize)
const pageSlice = (rows, page) => rows.slice((page - 1) * pageSize, page * pageSize)
const visibleDeposits = computed(() => pageSlice(deposits.value, currentPage.value))
const visibleEntities = (deposit) => pageSlice(deposit.records, entityPages.value[deposit.id] || 1)

watch(() => props.outcomes?.records, () => {
  currentPage.value = 1
  entityPages.value = {}
})
</script>
