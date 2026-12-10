<template>
  <div class="flex min-h-screen flex-col bg-gray-50">
    <a href="#main-content" class="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-md focus:bg-white focus:p-3 focus:text-indigo-700">Skip to content</a>
    <nav v-if="publicationOnly" id="webhdp-primary-navigation" aria-label="Main navigation" class="border-b border-gray-200 bg-white">
      <div class="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-3 px-4 py-4 sm:px-6">
        <router-link to="/model-publication" class="text-lg font-semibold text-gray-900 hover:text-indigo-700">
          WebHDP
        </router-link>
        <div class="flex items-center gap-4">
          <router-link to="/model-publication/samples" class="text-sm font-medium text-indigo-700 hover:underline">
            Sample downloads
          </router-link>
          <button type="button" class="rounded-md border border-gray-200 px-3 py-1.5 text-sm text-gray-700 hover:bg-gray-50" @click="handleLogout">
            Sign out
          </button>
        </div>
      </div>
    </nav>
    <nav v-else id="webhdp-primary-navigation" aria-label="Main navigation" class="sticky top-0 z-40 border-b border-gray-200 bg-white/95 backdrop-blur">
      <div class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div class="flex min-h-[64px] flex-wrap items-center justify-between gap-3 py-3">
          <div class="flex items-center gap-3 min-w-0">
            <router-link
              to="/dashboard"
              class="text-lg font-semibold tracking-tight text-gray-900 hover:text-indigo-700 transition-colors"
            >
              WebHDP
            </router-link>
            <span class="hidden sm:inline-flex items-center rounded-full border border-gray-200 bg-gray-50 px-2.5 py-1 text-[11px] font-medium uppercase tracking-wide text-gray-600">
              {{ roleLabel }}
            </span>
            <router-link
              v-if="route.path !== '/onboarding'"
              to="/workflow/upload"
              class="inline-flex items-center rounded-md bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white shadow-sm transition-colors hover:bg-indigo-700"
            >
              + New Upload
            </router-link>
          </div>

          <div class="flex items-center gap-2 sm:gap-3">
            <div v-if="authStore.user?.role === 'admin' && versionInfo" class="hidden md:flex flex-col items-end">
              <span class="text-[10px] font-mono text-gray-400 leading-none">v{{ versionInfo.version }}</span>
              <span class="text-[9px] font-mono text-gray-300 leading-none mt-0.5">
                {{ formatTimestamp(versionInfo.timestamp) }}
              </span>
            </div>
            <router-link
              to="/account/configuration"
              class="rounded-md border border-gray-200 bg-white px-3 py-1.5 text-xs font-medium text-gray-700 transition-colors hover:border-gray-300 hover:bg-gray-50 hover:text-gray-900"
            >
              Account
            </router-link>
            <NotificationBell />
            <span v-if="authStore.user" class="hidden lg:inline max-w-[220px] truncate text-xs text-gray-500">
              {{ authStore.user.email }}
            </span>
            <button
              @click="handleLogout"
              class="rounded-md border border-gray-200 bg-white px-3 py-1.5 text-xs font-medium text-gray-700 transition-colors hover:border-gray-300 hover:bg-gray-50 hover:text-gray-900"
            >
              Logout
            </button>
          </div>
        </div>

        <div class="relative flex flex-wrap items-center gap-1 pb-2 sm:gap-2">
          <router-link v-for="item in primaryItems" :key="item.to" :to="item.to"
            :aria-current="isRouteActive(item.to) ? 'page' : undefined"
            class="rounded-md px-1.5 py-2 text-sm font-medium hover:bg-slate-100 focus-visible:outline-indigo-600 sm:px-2.5"
            :class="isRouteActive(item.to) ? 'bg-indigo-50 text-indigo-800' : 'text-slate-700'">
            {{ item.label }}
          </router-link>
          <details ref="moreMenu" class="sm:ml-auto" @keydown.esc.stop="closeMore(true)">
            <summary ref="moreToggle" class="flex cursor-pointer list-none items-center gap-1 rounded-md px-1.5 py-2 text-sm font-medium text-slate-700 hover:bg-slate-100 focus-visible:outline-indigo-600 sm:px-2.5 [&::-webkit-details-marker]:hidden">
              More <ChevronDownIcon class="h-4 w-4" aria-hidden="true" />
            </summary>
            <div class="absolute inset-x-0 top-full max-h-[60dvh] overflow-y-auto rounded-lg border border-slate-200 bg-white p-2 shadow-lg sm:left-auto sm:w-80" aria-label="More destinations">
              <section v-for="group in navigationGroups" :key="group.label" class="border-b border-slate-100 px-1 py-2 last:border-b-0">
                <h2 class="px-2 text-xs font-semibold text-slate-500">{{ group.label }}</h2>
                <router-link v-for="item in group.items" :key="item.to" :to="item.to"
                  :aria-current="isRouteActive(item.to) ? 'page' : undefined" @click="closeMore()"
                  class="block rounded-md px-2 py-2 text-sm hover:bg-indigo-50 focus-visible:outline-indigo-600"
                  :class="isRouteActive(item.to) ? 'font-semibold text-indigo-800' : 'text-slate-700'">
                  {{ item.label }}
                </router-link>
                <a v-if="group.reportIssue" href="/issues/report" @click="handleReportIssue"
                  class="block rounded-md px-2 py-2 text-sm text-slate-700 hover:bg-indigo-50 focus-visible:outline-indigo-600">Report Issue</a>
              </section>
            </div>
          </details>
        </div>
      </div>
    </nav>

    <main id="main-content" tabindex="-1" class="flex-1">
      <router-view :key="route.path" />
    </main>

    <footer class="border-t border-gray-200 bg-white px-4 py-5">
      <LegalLinks />
    </footer>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { useSystemStore } from '@/stores/system'
import { useNotificationStore } from '@/stores/notifications'
import api from '@/services/api'
import { ChevronDownIcon } from '@heroicons/vue/24/outline'
import { buildIssueDraftContext, saveIssueDraftContext } from '@/utils/issueDraft'
import NotificationBell from '@/components/layout/NotificationBell.vue'
import LegalLinks from '@/components/legal/LegalLinks.vue'

const router = useRouter()
const route = useRoute()
const authStore = useAuthStore()
const systemStore = useSystemStore()
const notificationStore = useNotificationStore()
const versionInfo = ref(null)
const moreMenu = ref(null)
const moreToggle = ref(null)
const publicationOnly = computed(() => Boolean(authStore.user?.model_publication_only))

const fetchVersion = async () => {
  try {
    const result = await api.get('/admin/version', { suppressGlobalError: true })
    if (result.success) {
      versionInfo.value = result.data
    }
  } catch {
    versionInfo.value = null
  }
}

const formatTimestamp = (ts) => {
  if (!ts) return ''
  try {
    const date = new Date(ts)
    return date.toLocaleString('de-DE', {
      day: '2-digit',
      month: '2-digit',
      year: '2-digit',
      hour: '2-digit',
      minute: '2-digit'
    })
  } catch (e) {
    return ts
  }
}

const role = computed(() => authStore.user?.role || 'user')
const roleLabel = computed(() => {
  if (role.value === 'admin') return 'Admin'
  if (role.value === 'moderator') return 'Moderator'
  if (Array.isArray(authStore.user?.groups) && authStore.user.groups.includes('developer')) return 'Developer'
  return 'User'
})

const primaryItems = [
  { label: 'Dashboard', to: '/dashboard' },
  { label: 'Uploads', to: '/uploads' },
  { label: 'Submissions', to: '/submissions' },
  { label: 'Guides', to: '/docs/workshop-workflows' }
]

const navigationGroups = computed(() => {
  const isAdmin = role.value === 'admin'
  const canReview = isAdmin || role.value === 'moderator'
  const isDeveloper = canReview || authStore.hasCapability('developer_access') || authStore.hasGroup('developer')
  const groups = [
    { label: 'Workflows', items: [
      { label: 'Getting started', to: '/onboarding' },
      { label: 'Practice with a 3D model', to: '/tutorial/3d' },
      { label: 'Prepare a 3D Sandbox draft', to: '/model-publication' },
      { label: 'Records Explorer', to: '/records/explorer' },
      { label: 'Datasets', to: '/datasets', extended: true }
    ] },
    { label: 'Workspace tools', items: [
      { label: 'Tools', to: '/tools' },
      { label: 'HPC access', to: '/hpc-resources' },
      { label: 'Linked processing', to: '/link/jobs' },
      { label: 'Connected apps', to: '/account/connected-apps' },
      ...((authStore.institutions?.length || isAdmin) ? [{ label: 'Institutions', to: '/account/institutions', extended: true }] : [])
    ] },
    { label: 'Administration', items: [
      ...(canReview ? [{ label: isAdmin ? 'Admin Panel' : 'Review Panel', to: '/admin/dashboard' }] : []),
      ...(isAdmin ? [
        { label: 'Initial setup', to: '/admin/setup', extended: true },
        { label: 'Session monitoring', to: '/admin/session-monitoring', extended: true },
        { label: 'HPC administration', to: '/admin/hpc-access', extended: true },
        { label: 'WebHDP-Link', to: '/admin/webhdp-link' },
        { label: 'Settings', to: '/settings', extended: true }
      ] : []),
      ...(isDeveloper ? [{ label: 'Developer', to: '/developer', extended: true }] : [])
    ] },
    { label: 'Help', reportIssue: !systemStore.coreOnly, items: [
      { label: 'All documentation', to: '/docs' },
      { label: 'Issues', to: '/issues', extended: true }
    ] }
  ]
  return groups.map(group => ({
    ...group,
    items: group.items.filter(item => !systemStore.coreOnly || !item.extended)
  })).filter(group => group.items.length)
})

const isRouteActive = (targetPath) => {
  if (!targetPath) return false
  if (targetPath === '/docs/workshop-workflows') return route.path.startsWith('/docs/')
  if (targetPath === '/admin/dashboard') return route.path === '/admin/dashboard' || route.path.startsWith('/admin/review')
  return route.path === targetPath || route.path.startsWith(`${targetPath}/`)
}

function closeMore(restoreFocus = false) {
  if (!moreMenu.value?.open) return
  moreMenu.value.open = false
  if (restoreFocus) moreToggle.value?.focus()
}

function closeMoreOnOutsideClick(event) {
  if (!moreMenu.value?.contains(event.target)) closeMore()
}

onMounted(() => {
  document.addEventListener('pointerdown', closeMoreOnOutsideClick)
  if (authStore.user?.role === 'admin') {
    fetchVersion()
  }
  if (authStore.token && !publicationOnly.value) {
    notificationStore.startPolling()
  }
})

onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', closeMoreOnOutsideClick)
  notificationStore.stopPolling()
})

watch(() => route.fullPath, () => closeMore())
watch(
  () => authStore.user?.role,
  (nextRole) => {
    if (nextRole === 'admin' && !versionInfo.value) {
      fetchVersion()
    }
  }
)

watch(
  () => authStore.token,
  (nextToken) => {
    if (nextToken && !publicationOnly.value) {
      notificationStore.startPolling()
    } else {
      notificationStore.reset()
    }
  }
)

const handleLogout = () => {
  notificationStore.reset()
  authStore.logout()
  router.push('/login')
}

const handleReportIssue = (event) => {
  if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button > 0) return
  event.preventDefault()
  saveIssueDraftContext(buildIssueDraftContext({ route, user: authStore.user }))
  router.push('/issues/report')
}
</script>
