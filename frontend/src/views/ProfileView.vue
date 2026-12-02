<template>
  <div class="h-full overflow-y-auto scroll-thin">
    <div class="mx-auto max-w-[720px] px-4 py-8 sm:px-6 lg:py-10">
      <PageHeader title="Profile" />

      <form v-if="me" class="panel mt-7 space-y-5 p-6" @submit.prevent="save">
        <div class="flex items-center gap-4">
          <img v-if="preview || me.avatar" :src="preview || me.avatar" alt="" class="h-16 w-16 rounded-full object-cover" />
          <div v-else aria-hidden="true" class="flex h-16 w-16 items-center justify-center rounded-full bg-avatar text-avatar-ink text-xl font-bold">{{ me.full_name[0].toUpperCase() }}</div>
          <label v-if="!me.platform" class="btn-ghost cursor-pointer">Change photo<input type="file" accept="image/*" class="sr-only" @change="pickAvatar" /></label>
        </div>
        <div class="grid gap-3 sm:grid-cols-2">
          <div><label class="label" for="p-first">First name</label><input id="p-first" v-model="form.first_name" class="input" /></div>
          <div><label class="label" for="p-last">Last name</label><input id="p-last" v-model="form.last_name" class="input" /></div>
          <div><label class="label" for="p-email">Email</label><input id="p-email" v-model="form.email" type="email" class="input" /></div>
          <div v-if="!me.platform"><label class="label" for="p-job">Job title</label><input id="p-job" v-model="form.job_title" class="input" /></div>
        </div>
        <dl class="grid grid-cols-3 gap-3 rounded-[16px] bg-white/60 p-4 text-sm">
          <div><dt class="text-xs text-muted">Username</dt><dd class="mt-0.5 font-semibold">{{ me.username }}</dd></div>
          <div><dt class="text-xs text-muted">Role</dt><dd class="mt-0.5 font-semibold">{{ me.role_label }}</dd></div>
          <div><dt class="text-xs text-muted">Department</dt><dd class="mt-0.5 font-semibold">{{ me.department?.name || '—' }}</dd></div>
        </dl>
        <p v-if="msg" class="text-sm" :class="err ? 'text-bad' : 'text-ok'">{{ msg }}</p>
        <div class="flex justify-end"><button class="btn-primary" :disabled="busy">Save changes</button></div>
      </form>

      <section v-inview class="panel mt-5 p-6">
        <h2 class="text-[15px] font-semibold">Password</h2>
        <p class="mt-1 mb-4 text-sm text-muted">
          <template v-if="me.password_changed_at">Last changed {{ fmtDate(me.password_changed_at) }}. </template>
          Forgotten passwords can be reset from the sign-in page with your email.
        </p>
        <ChangePasswordForm />
      </section>

      <section v-inview class="panel mt-5 p-6">
        <h2 class="mb-3 text-[15px] font-semibold">Two-step sign-in</h2>
        <TwoFactorSection />
      </section>

      <section v-inview class="panel mt-5 p-6">
        <h2 class="text-[15px] font-semibold">Appearance</h2>
        <p class="mt-1 text-sm text-muted">Light or dark, and the background behind the panels. Moving backgrounds stay still if your device asks for reduced motion. Saved on this device only.</p>
        <div class="mt-4 flex flex-wrap items-center gap-3"><span class="text-sm font-medium text-ink-2">Mode</span>
          <Segmented :model-value="prefs.theme" label="Colour mode" :options="THEMES" @update:model-value="setTheme" /></div>
        <BackdropPicker class="mt-5" :model-value="prefs.backdrop" label="Background" @update:model-value="setBackdrop" :options="BACKDROPS" />
      </section>

      <section v-if="!me.platform" v-inview class="panel mt-5 border border-bad/25 p-6">
        <h2 class="text-[15px] font-semibold text-bad">Delete my account</h2>
        <p class="mt-1 text-sm text-muted">Removes your account and your question history. Documents you uploaded stay with
          {{ me.organization?.name }}, and the activity log keeps your name. This cannot be undone.</p>
        <form v-if="deleting" class="mt-4 flex flex-wrap items-end gap-2" @submit.prevent="deleteAccount">
          <div class="min-w-[240px] flex-1"><label class="label" for="del-pass">Your password</label>
            <PasswordInput id="del-pass" v-model="deletePassword" autocomplete="current-password" /></div>
          <button type="button" class="btn-ghost" @click="deleting = false">Cancel</button>
          <button class="btn-danger" :disabled="!deletePassword">Delete my account</button>
        </form>
        <button v-else type="button" class="btn-danger mt-4" @click="deleting = true">Delete my account…</button>
        <p v-if="deleteError" class="mt-3 rounded-[14px] bg-bad-soft px-3.5 py-2.5 text-sm text-bad">{{ deleteError }}</p>
      </section>
    </div>
  </div>
</template>

<script setup>
import { computed, reactive, ref } from 'vue'
import api, { errorText } from '../api'
import PageHeader from '../components/PageHeader.vue'
import BackdropPicker from '../components/BackdropPicker.vue'
import ChangePasswordForm from '../components/ChangePasswordForm.vue'
import PasswordInput from '../components/PasswordInput.vue'
import TwoFactorSection from '../components/TwoFactorSection.vue'
import { fmtDate } from '../format'
import { useRouter } from 'vue-router'
import { logout } from '../session'

const router = useRouter()
const deleting = ref(false)
const deletePassword = ref('')
const deleteError = ref('')
async function deleteAccount() {
  deleteError.value = ''
  try {
    await api.delete('/auth/me/', { data: { password: deletePassword.value } })
    logout()
    router.push('/')
  } catch (e) { deleteError.value = errorText(e) }
}
import Segmented from '../components/Segmented.vue'
import { BACKDROPS, prefs, session, setBackdrop, setTheme, THEMES } from '../session'
import { toast } from '../toast'

const me = computed(() => session.me)
const form = reactive({ first_name: me.value.first_name, last_name: me.value.last_name, email: me.value.email, job_title: me.value.job_title })
const avatar = ref(null)
const preview = ref(null)
const msg = ref('')
const err = ref(false)
const busy = ref(false)

function pickAvatar(e) {
  avatar.value = e.target.files[0]
  if (avatar.value) preview.value = URL.createObjectURL(avatar.value)
}

async function save() {
  busy.value = true
  msg.value = ''
  const fd = new FormData()
  Object.entries(form).forEach(([k, v]) => fd.append(k, v ?? ''))
  if (avatar.value) fd.append('avatar', avatar.value)
  try {
    session.me = (await api.patch('/auth/me/', fd)).data
    err.value = false
    msg.value = ''
    toast('Profile saved')
  } catch (e) { err.value = true; msg.value = errorText(e) } finally { busy.value = false }
}
</script>
