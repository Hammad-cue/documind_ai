<template>
  <div class="flex min-h-full items-center justify-center px-4 py-12">
    <Transition name="rise" appear>
      <div class="w-full max-w-[440px]">
        <router-link to="/" class="mb-8 flex justify-center"><Logo /></router-link>
        <form class="glass-strong space-y-4 rounded-[28px] p-7" @submit.prevent="submit">
          <div>
            <h1 class="text-[24px] font-bold tracking-[-0.03em]">Choose a new password</h1>
            <p class="mt-1 text-sm text-muted">You'll be signed out on every device, then you can sign in with it.</p>
          </div>
          <div><label class="label" for="n-pass">New password</label><PasswordInput id="n-pass" v-model="password" /></div>
          <div><label class="label" for="n-pass2">Confirm new password</label><PasswordInput id="n-pass2" v-model="confirm" /></div>
          <PasswordRules v-model:valid="ok" :password="password" :confirm="confirm" />
          <p v-if="error" class="rounded-[14px] bg-bad-soft px-3.5 py-2.5 text-sm text-bad">{{ error }}
            <router-link v-if="expired" to="/forgot-password" class="link ml-1">Ask for a new link</router-link></p>
          <button class="btn-primary w-full" :disabled="busy || !ok">{{ busy ? 'Saving…' : 'Set new password' }}</button>
        </form>
      </div>
    </Transition>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import api, { errorText } from '../api'
import Logo from '../components/Logo.vue'
import PasswordInput from '../components/PasswordInput.vue'
import PasswordRules from '../components/PasswordRules.vue'
import { logout } from '../session'

const route = useRoute()
const router = useRouter()
const password = ref('')
const confirm = ref('')
const ok = ref(false)
const busy = ref(false)
const error = ref('')
const expired = ref(false)

async function submit() {
  busy.value = true
  error.value = ''
  try {
    await api.post('/auth/password/reset/confirm/', { uid: route.params.uid, token: route.params.token,
      new_password: password.value, new_password_confirm: confirm.value })
    logout()
    router.push({ path: '/login', query: { notice: 'reset' } })
  } catch (e) {
    expired.value = /invalid or has expired/.test(e.response?.data?.detail || '')
    error.value = errorText(e)
  } finally { busy.value = false }
}
</script>
