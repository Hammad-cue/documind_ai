<template>
  <div class="flex min-h-full items-center justify-center px-4 py-12">
    <Transition name="rise" appear>
      <div class="w-full max-w-[480px]">
        <router-link to="/" class="mb-8 flex justify-center"><Logo /></router-link>
        <form class="glass-strong space-y-4 rounded-[28px] p-7" novalidate @submit.prevent="submit">
          <div>
            <h1 class="text-[24px] font-bold tracking-[-0.03em]">Create your organization</h1>
            <p class="mt-1 text-sm text-muted">You'll be its first admin and can add your team afterwards.</p>
          </div>
          <div>
            <label class="label" for="r-org">Organization name</label>
            <input id="r-org" v-model.trim="form.organization_name" class="input" placeholder="e.g. Khan & Associates" maxlength="200" required />
            <p v-if="fieldError.organization_name" class="field-error">{{ fieldError.organization_name }}</p>
          </div>
          <div class="grid grid-cols-2 gap-3">
            <div><label class="label" for="r-first">First name</label><input id="r-first" v-model.trim="form.first_name" class="input" autocomplete="given-name" /></div>
            <div><label class="label" for="r-last">Last name</label><input id="r-last" v-model.trim="form.last_name" class="input" autocomplete="family-name" /></div>
          </div>
          <div>
            <label class="label" for="r-user">Username</label>
            <input id="r-user" v-model.trim="form.username" class="input" autocomplete="username" maxlength="30" required
                   :aria-invalid="!!usernameProblem" aria-describedby="r-user-help" />
            <p id="r-user-help" :class="usernameProblem ? 'field-error' : 'mt-1.5 text-xs text-muted'">
              {{ usernameProblem || fieldError.username || '3–30 characters: starts with a letter; letters, digits, dots or underscores.' }}
            </p>
          </div>
          <div>
            <label class="label" for="r-email">Email</label>
            <input id="r-email" v-model.trim="form.email" type="email" class="input" autocomplete="email" required />
            <p :class="fieldError.email ? 'field-error' : 'mt-1.5 text-xs text-muted'">{{ fieldError.email || 'Used to reset your password if you forget it.' }}</p>
          </div>
          <div class="space-y-3">
            <div><label class="label" for="r-pass">Password</label><PasswordInput id="r-pass" v-model="form.password" /></div>
            <div><label class="label" for="r-pass2">Confirm password</label><PasswordInput id="r-pass2" v-model="form.password_confirm" /></div>
            <PasswordRules v-model:valid="passwordOk" :password="form.password" :confirm="form.password_confirm"
                           :context="{ username: form.username, email: form.email, first_name: form.first_name, last_name: form.last_name, organization_name: form.organization_name }" />
          </div>
          <p v-if="error" class="rounded-[14px] bg-bad-soft px-3.5 py-2.5 text-sm text-bad">{{ error }}</p>
          <p v-if="done" class="rounded-[14px] bg-ok-soft px-3.5 py-2.5 text-sm text-ok">Organization created. Taking you to sign in…</p>
          <button class="btn-primary w-full" :disabled="busy || !ready">{{ busy ? 'Creating…' : 'Create organization' }}</button>
          <p class="text-center text-sm text-muted">Already have an account? <router-link to="/login" class="link">Sign in</router-link></p>
        </form>
      </div>
    </Transition>
  </div>
</template>

<script setup>
import { computed, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import api, { errorText } from '../api'
import Logo from '../components/Logo.vue'
import PasswordInput from '../components/PasswordInput.vue'
import PasswordRules from '../components/PasswordRules.vue'
import { usernameProblemOf } from '../format'

const router = useRouter()
const form = reactive({ organization_name: '', first_name: '', last_name: '', username: '', email: '', password: '', password_confirm: '' })
const error = ref('')
const fieldError = ref({})
const busy = ref(false)
const done = ref(false)
const passwordOk = ref(false)

const usernameProblem = computed(() => form.username ? usernameProblemOf(form.username) : '')
const ready = computed(() => form.organization_name.length >= 2 && form.username && !usernameProblem.value
  && /.+@.+\..+/.test(form.email) && passwordOk.value)

async function submit() {
  if (!ready.value) return
  busy.value = true
  error.value = ''
  fieldError.value = {}
  try {
    await api.post('/auth/register-organization/', form)
    done.value = true
    setTimeout(() => router.push('/login'), 1200)
  } catch (e) {
    const d = e.response?.data
    if (d && typeof d === 'object' && !d.detail) {
      fieldError.value = Object.fromEntries(Object.entries(d).map(([k, v]) => [k, [].concat(v).join(' ')]))
      error.value = fieldError.value.password || fieldError.value.password_confirm || ''
    } else error.value = errorText(e)
  } finally {
    busy.value = false
  }
}
</script>
