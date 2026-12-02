<template>
  <div class="flex min-h-full items-center justify-center px-4 py-12">
    <Transition name="rise" appear>
      <div class="w-full max-w-[400px]">
        <router-link to="/" class="mb-8 flex justify-center"><Logo /></router-link>
        <form class="glass-strong space-y-4 rounded-[28px] p-7" @submit.prevent="submit">
          <div>
            <h1 class="text-[24px] font-bold tracking-[-0.03em]">Reset your password</h1>
            <p class="mt-1 text-sm text-muted">Enter the email on your account. We'll send a link that works for one hour.</p>
          </div>
          <template v-if="!sent">
            <div><label class="label" for="f-email">Email</label><input id="f-email" v-model.trim="email" type="email" class="input" autocomplete="email" required /></div>
            <p v-if="error" class="rounded-[14px] bg-bad-soft px-3.5 py-2.5 text-sm text-bad">{{ error }}</p>
            <button class="btn-primary w-full" :disabled="busy || !email">{{ busy ? 'Sending…' : 'Send reset link' }}</button>
          </template>
          <p v-else class="rounded-[14px] bg-ok-soft px-3.5 py-3 text-sm text-ok">{{ sent }}</p>
          <p class="text-center text-sm text-muted">Remembered it? <router-link to="/login" class="link">Sign in</router-link></p>
          <p class="text-center text-xs text-muted">No email on your account? Ask your organization's admin to set a temporary password.</p>
        </form>
      </div>
    </Transition>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import api, { errorText } from '../api'
import Logo from '../components/Logo.vue'

const email = ref('')
const busy = ref(false)
const sent = ref('')
const error = ref('')

async function submit() {
  busy.value = true
  error.value = ''
  try {
    sent.value = (await api.post('/auth/password/reset/', { email: email.value })).data.detail
  } catch (e) { error.value = errorText(e) } finally { busy.value = false }
}
</script>
