<template>
  <div class="h-full overflow-y-auto scroll-thin">
    <div class="mx-auto max-w-[820px] px-4 py-8 sm:px-6 lg:py-10">
      <PageHeader title="Organization" subtitle="Your organization's name and size, and deleting it when you leave DocuMind." />

      <template v-if="org">
        <dl class="mt-7 grid grid-cols-2 gap-3 sm:grid-cols-4">
          <div v-for="s in stats" :key="s.label" class="panel p-4">
            <dt class="text-xs font-medium text-muted">{{ s.label }}</dt>
            <dd class="mt-1 text-[22px] font-bold tracking-[-0.02em]">{{ s.value }}</dd>
          </div>
        </dl>

        <form class="panel mt-5 space-y-3 p-6" @submit.prevent="rename">
          <h2 class="text-[15px] font-semibold">Name</h2>
          <div class="flex gap-2">
            <label for="o-name" class="sr-only">Organization name</label>
            <input id="o-name" v-model.trim="name" class="input" maxlength="200" required />
            <button class="btn-primary shrink-0" :disabled="busy || name.length < 2 || name === org.name">Save</button>
          </div>
          <p class="text-xs text-muted">Admins: {{ org.admins.join(', ') }} · created {{ fmtDate(org.created_at) }}</p>
        </form>

        <section class="panel mt-5 p-6">
          <div class="flex items-start justify-between gap-4">
            <div>
              <h2 class="text-[15px] font-semibold">Require two-step sign-in</h2>
              <p class="mt-1 text-sm text-muted">Everyone must also enter a code from an authenticator app when they sign in.
                People who haven't set it up are asked to before they can continue.
                {{ org.two_factor_members }} of {{ org.members }} people use it now.</p>
            </div>
            <SwitchRoot :model-value="org.require_two_factor" aria-label="Require two-step sign-in for everyone"
                        class="relative mt-1 h-6 w-11 shrink-0 rounded-full bg-black/15 transition data-[state=checked]:bg-ok"
                        @update:model-value="setRequire">
              <SwitchThumb class="block h-5 w-5 translate-x-0.5 rounded-full bg-white shadow transition data-[state=checked]:translate-x-[22px]" />
            </SwitchRoot>
          </div>
        </section>

        <section class="panel mt-5 border border-bad/25 p-6">
          <h2 class="text-[15px] font-semibold text-bad">Delete the organization</h2>
          <p class="mt-1 text-sm text-muted">Permanently removes everyone's accounts, all {{ org.documents }} documents and their files,
            the questions, facts, history and activity log. This cannot be undone.</p>
          <button type="button" class="btn-danger mt-4" @click="showDelete = true"><Trash2 :size="16" />Delete organization…</button>
        </section>
      </template>
    </div>

    <Modal :open="showDelete" title="Delete this organization?" @close="showDelete = false"
           :description="`Everything in ${org?.name} is deleted permanently, including ${org?.members} accounts. There is no undo.`">
      <form class="space-y-3" @submit.prevent="remove">
        <div>
          <label class="label" for="d-name">Type <b class="text-ink">{{ org?.name }}</b> to confirm</label>
          <input id="d-name" v-model="confirmName" class="input" autocomplete="off" />
        </div>
        <div><label class="label" for="d-pass">Your password</label><PasswordInput id="d-pass" v-model="password" autocomplete="current-password" /></div>
        <p v-if="error" class="rounded-[14px] bg-bad-soft px-3.5 py-2.5 text-sm text-bad">{{ error }}</p>
        <div class="flex justify-end gap-2">
          <button type="button" class="btn-ghost" @click="showDelete = false">Cancel</button>
          <button class="btn-danger" :disabled="busy || !nameMatches || !password">{{ busy ? 'Deleting…' : 'Delete everything' }}</button>
        </div>
      </form>
    </Modal>
  </div>
</template>

<script setup>
import { Trash2 } from '@lucide/vue'
import { SwitchRoot, SwitchThumb } from 'reka-ui'
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import api, { errorText } from '../api'
import Modal from '../components/Modal.vue'
import PageHeader from '../components/PageHeader.vue'
import PasswordInput from '../components/PasswordInput.vue'
import { fmtDate, fmtSize } from '../format'
import { loadMe, logout, session } from '../session'
import { toast } from '../toast'

const router = useRouter()
const org = ref(null)
const name = ref('')
const busy = ref(false)
const showDelete = ref(false)
const confirmName = ref('')
const password = ref('')
const error = ref('')

const stats = computed(() => [
  { label: 'People', value: org.value.members },
  { label: 'Documents', value: org.value.documents },
  { label: 'Storage', value: org.value.storage_bytes ? fmtSize(org.value.storage_bytes) : '0 KB' },
  { label: 'Admins', value: org.value.admins.length },
])
const norm = s => (s || '').trim().replace(/\s+/g, ' ').toLowerCase()
const nameMatches = computed(() => norm(confirmName.value) === norm(org.value?.name))

async function load() {
  org.value = (await api.get('/org/')).data
  name.value = org.value.name
}
async function rename() {
  busy.value = true
  try {
    org.value = (await api.patch('/org/', { name: name.value })).data
    await loadMe(true)
    toast('Organization renamed')
  } catch (e) { toast(errorText(e), { tone: 'bad' }) } finally { busy.value = false }
}
async function setRequire(on) {
  try {
    org.value = (await api.patch('/org/', { require_two_factor: on })).data
    await loadMe(true)
    toast(on ? 'Two-step sign-in is now required' : 'Two-step sign-in is now optional',
      { detail: on ? 'People without it will be asked to set it up.' : '' })
    if (on && session.me?.must_set_up_two_factor) router.push('/app/two-step')
  } catch (e) { toast(errorText(e), { tone: 'bad' }) }
}
async function remove() {
  busy.value = true
  error.value = ''
  try {
    await api.delete('/org/', { data: { confirm_name: confirmName.value, password: password.value } })
    logout()
    router.push({ path: '/login', query: { notice: 'deleted' } })
  } catch (e) { error.value = errorText(e) } finally { busy.value = false }
}
onMounted(load)
</script>
