<template>
  <div class="h-full overflow-y-auto scroll-thin">
    <div class="mx-auto max-w-[640px] px-4 py-8 sm:px-6 lg:py-14">
      <PageHeader title="Choose your password" subtitle="An admin set your current password. Pick your own before you continue: only you will know it." />
      <section class="panel mt-7 p-6">
        <ChangePasswordForm @done="router.replace(session.me?.platform ? '/app/platform' : '/app/ask')" />
      </section>
    </div>
  </div>
</template>

<script setup>
import { useRouter } from 'vue-router'
import ChangePasswordForm from '../components/ChangePasswordForm.vue'
import PageHeader from '../components/PageHeader.vue'
import { session } from '../session'

const router = useRouter()
</script>
