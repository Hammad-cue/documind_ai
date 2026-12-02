<template>
  <div class="h-full overflow-y-auto scroll-thin">
    <div class="mx-auto max-w-[680px] px-4 py-8 sm:px-6 lg:py-14">
      <PageHeader title="Set up two-step sign-in" subtitle="Your organization requires it. It takes a minute and protects the records if your password is ever stolen." />
      <section class="panel mt-7 p-6">
        <TwoFactorSection @done="router.replace('/app/ask')" />
      </section>
    </div>
  </div>
</template>

<script setup>
import { useRouter } from 'vue-router'
import PageHeader from '../components/PageHeader.vue'
import TwoFactorSection from '../components/TwoFactorSection.vue'

const router = useRouter()
</script>
