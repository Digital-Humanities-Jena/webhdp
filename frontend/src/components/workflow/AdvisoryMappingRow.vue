<template>
  <details class="rounded-md border border-gray-200">
    <summary class="cursor-pointer break-words p-3 font-medium">
      Entry {{ row.position + 1 }}
      <span v-if="row.asset" class="ml-1">{{ row.asset }}</span>
      <span class="ml-2 text-sm text-gray-600">{{ statusLabel(row.result.status) }}</span>
    </summary>
    <div class="space-y-4 border-t p-3">
      <details class="text-sm" v-if="row.result.row_sha256 || row.result.asset">
        <summary class="cursor-pointer text-indigo-700">Worksheet evidence</summary>
        <dl class="mt-1 break-all">
          <template v-if="row.result.row_sha256"><dt>Row SHA-256</dt><dd class="font-mono">{{ row.result.row_sha256 }}</dd></template>
          <template v-if="row.result.asset"><dt>Asset</dt><dd><pre>{{ pretty(row.result.asset) }}</pre></dd></template>
        </dl>
      </details>
      <section v-for="(report, profile) in row.result.profiles" :key="profile" class="space-y-2 border-t pt-3">
        <h4 class="font-semibold">{{ labels[profile] || profile }} <span class="font-normal text-gray-600">· {{ statusLabel(report.status) }}</span></h4>
        <p v-if="report.profile_version" class="text-xs text-gray-600">Profile {{ report.profile_version }}</p>
        <ul v-if="report.issues?.length" class="list-disc space-y-1 pl-5 text-sm text-amber-900">
          <li v-for="issue in report.issues" :key="issue">{{ issue }}</li>
        </ul>
        <dl class="divide-y divide-gray-100 text-sm">
          <div v-for="(field, name) in report.fields" :key="name" class="py-2">
            <dt class="font-medium">{{ name }} <span class="font-normal text-gray-600">· {{ statusLabel(field.status) }}</span></dt>
            <dd v-if="field.reason">{{ field.reason }}</dd>
            <dd v-if="field.status === 'verified'" class="mt-1">
              <pre>{{ pretty(field.value) }}</pre>
              <details v-if="field.evidence" class="mt-1">
                <summary class="cursor-pointer text-indigo-700">Source evidence</summary>
                <pre>{{ pretty(field.evidence) }}</pre>
              </details>
            </dd>
          </div>
        </dl>
        <div v-if="report.status === 'local_ready' && report.artifact" class="space-y-1 text-sm">
          <p v-if="report.artifact.scope">{{ report.artifact.scope }}</p>
          <p v-if="report.artifact.sha256" class="break-all text-xs text-gray-600">Artifact SHA-256 · {{ report.artifact.sha256 }}</p>
          <button v-if="canDownload" type="button" class="text-indigo-700 underline" @click="$emit('download', row.position, profile)">Download {{ labels[profile] }} artifact</button>
        </div>
        <details v-if="row.proposals?.[profile]" class="text-sm">
          <summary class="cursor-pointer text-indigo-700">Model proposals (read-only)</summary>
          <dl v-if="row.proposals[profile].selections" class="my-2 space-y-1">
            <div v-for="(id, target) in row.proposals[profile].selections" :key="target" class="flex flex-wrap gap-x-2">
              <dt class="font-medium">{{ target }}</dt>
              <dd v-if="row.proposals[profile].policy_holds?.[target]">Held by source contract</dd>
              <dd v-else>{{ id === 'REVIEW' ? 'Unresolved' : (row.proposals[profile].sources?.[id]?.column || id) }}</dd>
            </div>
          </dl>
          <div v-for="(hold, target) in row.proposals[profile].policy_holds" :key="target" class="my-1">
            {{ target }} · {{ hold.reason }}
            <span v-if="hold.model_selection">Model returned {{ row.proposals[profile].sources?.[hold.model_selection]?.column || hold.model_selection }}.</span>
          </div>
          <p v-if="row.proposals[profile].reason">{{ row.proposals[profile].reason }}</p>
          <details class="mt-1">
            <summary class="cursor-pointer">Proposal provenance</summary>
            <pre>{{ pretty(row.proposals[profile]) }}</pre>
          </details>
        </details>
      </section>
    </div>
  </details>
</template>

<script setup>
defineProps({ row: { type: Object, required: true }, canDownload: Boolean, labels: { type: Object, required: true } })
defineEmits(['download'])
const pretty = value => typeof value === 'string' ? value : JSON.stringify(value, null, 2)
const statusLabel = value => ({
  local_ready: 'Local artifact ready', partial: 'Partial mapping', held: 'Held',
  verified: 'Verified', omitted: 'Omitted',
}[value] || value)
</script>

<style scoped>
pre { white-space: pre-wrap; overflow-wrap: anywhere; font-size: .75rem; }
</style>
