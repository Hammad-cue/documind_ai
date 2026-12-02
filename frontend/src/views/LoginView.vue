<template>
  <div class="flex min-h-full items-center justify-center px-4 py-12">
    <Transition name="rise" appear>
      <div class="w-full max-w-[400px]">
        <router-link to="/" class="mb-8 flex justify-center"><Logo /></router-link>
        <form class="glass-strong space-y-4 rounded-[28px] p-7" @submit.prevent="submit">
          <div>
            <h1 class="text-[24px] font-bold tracking-[-0.03em]">Welcome back</h1>
            <p class="mt-1 text-sm text-muted">Sign in to your organization's records.</p>
          </div>
          <p v-if="notice && !ticket" class="rounded-[14px] bg-ok-soft px-3.5 py-2.5 text-sm text-ok">{{ notice }}</p>
          <template v-if="!ticket">
            <div><label class="label" for="u">Username</label><input id="u" v-model="username" class="input" autocomplete="username" required /></div>
            <div>
              <div class="flex items-baseline justify-between">
                <label class="label" for="p">Password</label>
                <router-link to="/forgot-password" class="link mb-1.5 text-xs">Forgot password?</router-link>
              </div>
              <PasswordInput id="p" v-model="password" autocomplete="current-password" />
            </div>
          </template>
          <template v-else>
            <div class="flex items-start gap-3 rounded-[14px] bg-white/55 p-3.5 text-sm">
              <ShieldCheck :size="20" class="mt-0.5 shrink-0 text-accent" aria-hidden="true" />
              <span>{{ useRecovery ? 'Enter one of the recovery codes you saved when you set up two-step sign-in.'
                : 'Open your authenticator app and enter the 6-digit code for DocuMind.' }}</span>
            </div>
            <div>
              <label class="label" for="code">{{ useRecovery ? 'Recovery code' : 'Code' }}</label>
              <input id="code" ref="codeEl" v-model.trim="code" class="input text-center font-mono text-[20px] tracking-[0.3em]"
                     :inputmode="useRecovery ? 'text' : 'numeric'" autocomplete="one-time-code" :maxlength="useRecovery ? 12 : 7" required />
            </div>
            <button type="button" class="link text-xs" @click="useRecovery = !useRecovery; code = ''">
              {{ useRecovery ? 'Use the authenticator app instead' : 'Lost your phone? Use a recovery code' }}</button>
          </template>
          <p v-if="error" class="rounded-[14px] bg-bad-soft px-3.5 py-2.5 text-sm text-bad">{{ error }}</p>
          <button class="btn-primary w-full" :disabled="busy">{{ busy ? 'Signing in…' : ticket ? 'Verify' : 'Sign in' }}</button>
          <p v-if="!ticket" class="text-center text-sm text-muted">New organization? <router-link to="/register" class="link">Create one</router-link></p>
          <p v-else class="text-center text-sm"><button type="button" class="link" @click="ticket = ''; error = ''">Back</button></p>
        </form>
      </div>
    </Transition>
  </div>
</template>

<script setup>
import { ShieldCheck } from '@lucide/vue'
import { computed, nextTick, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import api, { errorText } from '../api'
import Logo from '../components/Logo.vue'
import PasswordInput from '../components/PasswordInput.vue'
import { loadMe, startSession } from '../session'
import { toast } from '../toast'

const router = useRouter()
const route = useRoute()
const username = ref('')
const password = ref('')
const error = ref('')
const busy = ref(false)
const ticket = ref('')          // set after a correct password when two-step sign-in is on
const code = ref('')
const codeEl = ref(null)
const useRecovery = ref(false)
const NOTICES = {
  reset: 'Your password has been reset. Sign in with the new one.',
  deleted: 'The organization and everything in it has been deleted.',
  ended: 'Your session ended. Sign in again.',
}
const notice = computed(() => NOTICES[route.query.notice] || '')

async function finish(data) {
  startSession(data.access)          // the refresh token arrived as an HttpOnly cookie
  const me = await loadMe(true)
  if (data.recovery_codes_left !== undefined) {
    toast(`Recovery code used: ${data.recovery_codes_left} left`, { detail: 'Make new ones from your profile if you are running low.' })
  }
  const next = typeof route.query.next === 'string' && route.query.next.startsWith('/app') ? route.query.next : null
  router.push(me?.platform ? '/app/platform' : next || '/app/ask')
}

async function submit() {
  busy.value = true
  error.value = ''
  try {
    if (ticket.value) {
      await finish((await api.post('/auth/two-factor/verify/', { ticket: ticket.value, code: code.value })).data)
      return
    }
    const { data } = await api.post('/auth/token/', { username: username.value, password: password.value })
    if (data.two_factor_required) {
      ticket.value = data.ticket
      code.value = ''
      await nextTick()
      codeEl.value?.focus()
      return
    }
    await finish(data)
  } catch (e) {
    error.value = errorText(e, 'Could not sign in.')
    if (e.response?.status === 401 && /took too long/.test(error.value)) ticket.value = ''
  } finally {
    busy.value = false
  }
}
</script>
