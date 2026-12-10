<template>
  <main class="mx-auto max-w-2xl px-6 py-20 text-slate-900">
    <h1 class="text-3xl font-semibold">Page not found</h1>
    <p class="mt-3 text-slate-600">Check the address or choose a workflow from the guides.</p>
    <div class="mt-6 flex flex-wrap items-center gap-4">
      <router-link :to="authStore.isAuthenticated ? '/dashboard' : '/'"
        class="rounded-md bg-indigo-700 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-800">
        {{ authStore.isAuthenticated ? 'Go to dashboard' : 'Go to WebHDP home' }}
      </router-link>
      <router-link to="/docs/workshop-workflows" class="text-sm font-semibold text-indigo-700 underline">Browse workflow guides</router-link>
    </div>
  </main>
</template>

<script setup>
import { useAuthStore } from '@/stores/auth'

const authStore = useAuthStore()
</script>
