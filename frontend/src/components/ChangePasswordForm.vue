<template>
  <form class="space-y-3" @submit.prevent="submit">
    <div><label class="label" for="c-cur">Current password</label><PasswordInput id="c-cur" v-model="current" autocomplete="current-password" /></div>
    <div class="grid gap-3 sm:grid-cols-2">
      <div><label class="label" for="c-new">New password</label><PasswordInput id="c-new" v-model="next" /></div>
      <div><label class="label" for="c-new2">Confirm new password</label><PasswordInput id="c-new2" v-model="confirm" /></div>
    </div>
    <PasswordRules v-model:valid="ok" :password="next" :confirm="confirm" />
    <p v-if="error" class="rounded-[14px] bg-bad-soft px-3.5 py-2.5 text-sm text-bad">{{ error }}</p>
    <div class="flex items-center justify-between gap-3">
      <p class="text-xs text-muted">Changing it signs you out on every other device.</p>
      <button class="btn-primary" :disabled="busy || !ok || !current">{{ busy ? 'Saving…' : 'Change password' }}</button>
    </div>
  </form>
</template>

<script setup>
import { ref } from 'vue'
import api, { errorText } from '../api'
import { loadMe, startSession } from '../session'
import { toast } from '../toast'
import PasswordInput from './PasswordInput.vue'
import PasswordRules from './PasswordRules.vue'

const emit = defineEmits(['done'])
const current = ref('')
const next = ref('')
const confirm = ref('')
const ok = ref(false)
const busy = ref(false)
const error = ref('')

async function submit() {
  busy.value = true
  error.value = ''
  try {
    const { data } = await api.post('/auth/password/change/', { current_password: current.value,
      new_password: next.value, new_password_confirm: confirm.value })
    startSession(data.access)      // this session continues with fresh tokens (new cookie from the server)
    await loadMe(true)
    current.value = next.value = confirm.value = ''
    toast('Password changed', { detail: 'You were signed out on every other device.' })
    emit('done')
  } catch (e) { error.value = errorText(e) } finally { busy.value = false }
}
</script>
