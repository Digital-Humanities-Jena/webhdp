<template>
  <router-view v-if="isPipelineConstructorRoute" />

  <div v-else class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
    <div class="mb-6" v-if="isToolsIndex">
      <h1 class="text-2xl font-bold text-gray-900">Tools</h1>
      <p class="mt-1 text-sm text-gray-600">
        Choose a tool for checking files, testing a component, or managing a workspace.
      </p>
    </div>

    <div v-if="isToolsIndex">
      <p v-if="contextError" role="alert" class="text-sm text-slate-700">Could not load available tools.</p>
      <p v-else-if="!context" role="status" class="text-sm text-slate-600">Loading available tools…</p>
      <p v-else-if="!enabledItems.length" class="text-sm text-slate-700">No tools are available for your account on this deployment.</p>
      <div v-else class="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <router-link v-for="item in enabledItems" :key="item.href" :to="item.href"
          :data-testid="`tools-nav-enabled-${item.featureKey}`"
          class="flex items-start gap-3 rounded-xl border border-slate-200 bg-white p-4 hover:border-indigo-300 hover:bg-indigo-50 focus-visible:outline-indigo-600">
          <component :is="item.icon" aria-hidden="true" class="mt-0.5 h-5 w-5 shrink-0 text-indigo-700" />
          <div>
            <p class="font-semibold text-slate-900">{{ item.name }}</p>
            <p class="mt-1 text-sm text-slate-600">{{ item.description }}</p>
          </div>
        </router-link>
      </div>
      <button v-if="contextError" type="button" class="mt-3 text-sm text-indigo-700 underline" @click="loadContext">Try again</button>
      <router-link v-else-if="context && !enabledItems.length" to="/uploads" class="mt-3 inline-block text-sm text-indigo-700 underline">Open Uploads</router-link>
    </div>

    <div v-if="!isToolsIndex" class="lg:grid lg:grid-cols-12 lg:gap-x-5">
      <aside class="py-2 lg:py-0 lg:col-span-3">
        <router-link to="/tools" class="mb-3 inline-block text-sm font-medium text-indigo-700 underline">All tools</router-link>
        <nav aria-label="Available tools" class="hidden lg:block lg:space-y-1">
          <router-link
            v-for="item in enabledItems"
            :key="item.name"
            :to="item.href"
            :data-testid="`tools-nav-enabled-${item.featureKey}`"
            :class="[
              isActive(item.href)
                ? 'bg-gray-50 text-indigo-700 hover:text-indigo-700 hover:bg-white'
                : 'text-gray-900 hover:text-gray-900 hover:bg-gray-50',
              'group rounded-md px-3 py-2 flex min-w-max items-center text-sm font-medium lg:min-w-0'
            ]"
          >
            <component
              :is="item.icon"
              :class="[
                isActive(item.href)
                  ? 'text-indigo-500 group-hover:text-indigo-500'
                  : 'text-gray-400 group-hover:text-gray-500',
                'flex-shrink-0 -ml-1 mr-3 h-6 w-6'
              ]"
              aria-hidden="true"
            />
            <span class="truncate">{{ item.name }}</span>
          </router-link>

        </nav>

      </aside>

      <div class="mt-6 space-y-6 lg:mt-0 lg:col-span-9">
        <router-view />
      </div>
    </div>

    <details v-if="disabledItems.length" class="mt-5 rounded-md border border-slate-200 bg-white p-3 text-sm text-slate-700">
      <summary class="cursor-pointer font-medium">Unavailable tools ({{ disabledItems.length }})</summary>
      <ul class="mt-3 grid gap-3 sm:grid-cols-2">
        <li v-for="item in disabledItems" :key="item.name" :data-testid="`tools-nav-disabled-${item.featureKey}`">
          <router-link v-if="item.href === '/tools/pipeline-preflight'" :to="item.href" class="font-medium text-indigo-700 underline">{{ item.name }}</router-link>
          <span v-else class="font-medium">{{ item.name }}</span>
          <p class="text-xs text-slate-600">{{ item.disabledReason }}</p>
        </li>
      </ul>
    </details>
  </div>
</template>

<script setup>
import { computed, onMounted, provide, ref } from 'vue'
import { useRoute } from 'vue-router'
import {
  BeakerIcon,
  ClipboardDocumentCheckIcon,
  WrenchScrewdriverIcon,
  SparklesIcon,
  DocumentMagnifyingGlassIcon,
  CpuChipIcon,
  ArrowDownTrayIcon,
  TrashIcon,
  RectangleStackIcon,
} from '@heroicons/vue/24/outline'
import toolsService from '@/services/tools.service'

const route = useRoute()
const context = ref(null)
const contextError = ref(false)
const isToolsIndex = computed(() => route.name === 'ToolsOverview')
const isPipelineConstructorRoute = computed(() => route.name === 'PipelineConstructor')

const rawNavigation = [
  {
    name: 'Playground',
    description: 'Try one HDP Component with a sample or your own file.',
    href: '/tools/playground',
    icon: BeakerIcon,
    featureKey: 'native_playground'
  },
  {
    name: 'Pipeline Constructor',
    description: 'Connect components, check their inputs, and save a pipeline.',
    href: '/tools/pipeline-constructor',
    icon: RectangleStackIcon,
    featureKey: 'pipeline_constructor'
  },
  {
    name: 'Pipeline Preflight',
    description: 'Check the inputs and requirements before processing.',
    href: '/tools/pipeline-preflight',
    icon: ClipboardDocumentCheckIcon,
    featureKey: 'pipeline_preflight'
  },
  {
    name: 'MSF Validator (Local)',
    description: 'Check a local metadata spreadsheet against its source files.',
    href: '/tools/msf-validator-local',
    icon: WrenchScrewdriverIcon,
    featureKey: 'msf_validator_local'
  },
  {
    name: 'MSF Reference Repair',
    description: 'Find and correct file references in a spreadsheet.',
    href: '/tools/msf-reference-repair',
    icon: WrenchScrewdriverIcon,
    featureKey: 'msf_reference_repair'
  },
  {
    name: 'Metadata Normalizer',
    description: 'Review how spreadsheet values are normalized.',
    href: '/tools/metadata-normalizer',
    icon: SparklesIcon,
    featureKey: 'metadata_normalizer'
  },
  {
    name: 'Output Preview QA',
    description: 'Inspect representative files and processing outputs.',
    href: '/tools/output-preview-qa',
    icon: DocumentMagnifyingGlassIcon,
    featureKey: 'output_preview_qa'
  },
  {
    name: 'HPC Diagnostics',
    description: 'Check the connection to the compute service.',
    href: '/tools/hpc-diagnostics',
    icon: CpuChipIcon,
    featureKey: 'hpc_diagnostics'
  },
  {
    name: 'HDP Component Installer',
    description: 'Validate and install a component for this deployment.',
    href: '/tools/hdp-components/install',
    icon: ArrowDownTrayIcon,
    featureKey: 'hdp_component_installer'
  },
  {
    name: 'Session Cleanup',
    description: 'Review which session files can be removed.',
    href: '/tools/session-cleanup',
    icon: TrashIcon,
    featureKey: 'session_cleanup'
  },
  {
    name: 'Zenodo Batch Ops',
    description: 'Review and manage records in bulk for a Zenodo community.',
    href: '/tools/zenodo-batch-operations',
    icon: RectangleStackIcon,
    featureKey: 'zenodo_batch_operations'
  },
  {
    name: 'Zenodo Account Retrieval',
    description: 'Retrieve accessible records using a Zenodo account.',
    href: '/tools/zenodo-account-retrieval',
    icon: ArrowDownTrayIcon,
    featureKey: 'zenodo_account_retrieval'
  },
  {
    name: 'Zenodo OAI Harvest',
    description: 'Collect public repository metadata through OAI-PMH.',
    href: '/tools/zenodo-oai-harvest',
    icon: ArrowDownTrayIcon,
    featureKey: 'zenodo_oai_harvest'
  },
  {
    name: 'Community Moderation',
    description: 'Review and act on Zenodo community requests.',
    href: '/tools/community-moderation',
    icon: RectangleStackIcon,
    featureKey: 'community_moderation'
  },
  {
    name: 'Community Migration',
    description: 'Plan and review changes to community records.',
    href: '/tools/community-migration',
    icon: RectangleStackIcon,
    featureKey: 'community_migration'
  }
]

const navigation = computed(() => context.value ? rawNavigation.map((item) => {
  const feature = context.value.features?.[item.featureKey] || {}
  return {
    ...item,
    enabled: !!feature.enabled,
    disabledReason: feature.reason || 'Unavailable'
  }
}) : [])

const enabledItems = computed(() => navigation.value.filter((item) => item.enabled))
const disabledItems = computed(() => navigation.value.filter((item) => !item.enabled))

const isActive = (href) => route.path.startsWith(href)

const loadContext = async () => {
  contextError.value = false
  try {
    const response = await toolsService.getContext()
    context.value = response.data || null
    contextError.value = !context.value
  } catch {
    contextError.value = true
  }
}

provide('tools-context', { context, contextError, loadContext })


onMounted(loadContext)
</script>
