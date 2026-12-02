<template>
  <div class="h-full overflow-y-auto scroll-thin">
    <div class="mx-auto max-w-[1180px] px-4 py-8 sm:px-6 lg:py-10">
      <PageHeader title="Organizations" subtitle="Every organization on DocuMind: size, activity and status. You never see their documents or questions." />

      <dl v-if="totals" class="mt-7 grid grid-cols-2 gap-3 sm:grid-cols-5">
        <div v-for="s in totalCards" :key="s.label" class="panel p-4">
          <dt class="text-xs font-medium text-muted">{{ s.label }}</dt>
          <dd class="mt-1 text-[22px] font-bold tracking-[-0.02em]">{{ s.value }}</dd>
        </div>
      </dl>

      <section class="panel mt-5 overflow-x-auto scroll-thin">
        <table class="w-full min-w-[860px] text-left text-[14px]">
          <thead>
            <tr class="border-b border-line text-[12px] font-semibold text-muted">
              <th class="px-5 py-3">Organization</th><th class="px-3 py-3">People</th><th class="px-3 py-3">Documents</th>
              <th class="px-3 py-3">Storage</th><th class="px-3 py-3">Last activity</th><th class="px-3 py-3">Status</th><th class="px-5 py-3" />
            </tr>
          </thead>
          <tbody class="divide-y divide-line">
            <tr v-for="o in orgs" :key="o.id" class="align-top">
              <td class="px-5 py-3.5">
                <div class="font-semibold">{{ o.name }}</div>
                <div class="text-[12px] text-muted">Created {{ fmtDate(o.created_at) }} · admin {{ o.admins.join(', ') || '—' }}</div>
              </td>
              <td class="px-3 py-3.5 tabular-nums">{{ o.members }}</td>
              <td class="px-3 py-3.5 tabular-nums">{{ o.documents }}</td>
              <td class="px-3 py-3.5 tabular-nums">{{ o.storage_bytes ? fmtSize(o.storage_bytes) : '—' }}</td>
              <td class="px-3 py-3.5 text-[13px] text-muted">{{ o.last_activity ? fmtAgo(o.last_activity) : 'never' }}</td>
              <td class="px-3 py-3.5">
                <span v-if="o.is_active" class="chip bg-ok-soft text-ok">Active</span>
                <span v-else class="chip bg-bad-soft text-bad" :title="o.suspended_reason">Suspended</span>
                <div v-if="!o.is_active" class="mt-1 max-w-[180px] text-[12px] text-muted">{{ o.suspended_reason }}</div>
              </td>
              <td class="px-5 py-3.5">
                <div class="flex justify-end gap-2">
                  <button v-if="o.is_active" type="button" class="btn-ghost min-h-9" @click="openAction(o, 'suspend')">Suspend</button>
                  <button v-else type="button" class="btn-ghost min-h-9" @click="reactivate(o)">Reactivate</button>
                  <button type="button" class="btn-danger min-h-9" :aria-label="`Delete ${o.name}`" @click="openAction(o, 'delete')"><Trash2 :size="15" /></button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
        <p v-if="!orgs.length" class="px-5 py-6 text-sm text-muted">No organizations yet.</p>
      </section>

      <section class="panel mt-5 p-5">
        <h2 class="text-[15px] font-semibold">Platform log</h2>
        <p class="mt-1 text-sm text-muted">Organizations created, suspended, reactivated and deleted. Kept even after an organization is deleted.</p>
        <ol class="mt-3 divide-y divide-line text-[14px]">
          <li v-for="e in events" :key="e.id" class="flex flex-wrap items-baseline gap-x-3 gap-y-0.5 py-2.5">
            <span class="w-[150px] shrink-0 text-[12px] text-muted">{{ fmtDateTime(e.created_at) }}</span>
            <span><b>{{ e.organization_name }}</b> {{ EVENT_TEXT[e.action] }} by {{ e.actor || 'someone' }}</span>
            <span v-if="e.metadata?.reason" class="text-muted">— {{ e.metadata.reason }}</span>
          </li>
        </ol>
      </section>
    </div>

    <Modal :open="!!acting" :title="acting?.op === 'delete' ? `Delete ${acting?.org.name}?` : `Suspend ${acting?.org.name}?`" @close="acting = null"
           :description="acting?.op === 'delete' ? 'Removes the organization, its accounts, documents and files permanently. There is no undo.'
                                                : 'Its people are signed out at once and cannot sign in until you reactivate it. Nothing is deleted.'">
      <form class="space-y-3" @submit.prevent="confirmAction">
        <div><label class="label" for="pa-reason">Reason (shown in the platform log)</label>
          <input id="pa-reason" v-model.trim="reason" class="input" maxlength="300" :required="acting?.op === 'suspend'" /></div>
        <div v-if="acting?.op === 'delete'">
          <label class="label" for="pa-name">Type <b class="text-ink">{{ acting.org.name }}</b> to confirm</label>
          <input id="pa-name" v-model="confirmName" class="input" autocomplete="off" />
        </div>
        <p v-if="error" class="rounded-[14px] bg-bad-soft px-3.5 py-2.5 text-sm text-bad">{{ error }}</p>
        <div class="flex justify-end gap-2">
          <button type="button" class="btn-ghost" @click="acting = null">Cancel</button>
          <button :class="acting?.op === 'delete' ? 'btn-danger' : 'btn-primary'"
                  :disabled="busy || (acting?.op === 'suspend' && !reason) || (acting?.op === 'delete' && !nameMatches)">
            {{ acting?.op === 'delete' ? 'Delete permanently' : 'Suspend' }}</button>
        </div>
      </form>
    </Modal>
  </div>
</template>

<script setup>
import { Trash2 } from '@lucide/vue'
import { computed, onMounted, ref } from 'vue'
import api, { errorText } from '../api'
import Modal from '../components/Modal.vue'
import PageHeader from '../components/PageHeader.vue'
import { fmtAgo, fmtDate, fmtDateTime, fmtSize } from '../format'
import { toast } from '../toast'

const EVENT_TEXT = { ORG_CREATED: 'was created', ORG_SUSPENDED: 'was suspended', ORG_REACTIVATED: 'was reactivated',
  ORG_DELETED: 'was deleted' }
const orgs = ref([])
const totals = ref(null)
const events = ref([])
const acting = ref(null)
const reason = ref('')
const confirmName = ref('')
const error = ref('')
const busy = ref(false)

const totalCards = computed(() => [
  { label: 'Organizations', value: totals.value.organizations },
  { label: 'Active', value: totals.value.active },
  { label: 'People', value: totals.value.members },
  { label: 'Documents', value: totals.value.documents },
  { label: 'Storage', value: totals.value.storage_bytes ? fmtSize(totals.value.storage_bytes) : '0 KB' },
])
const norm = s => (s || '').trim().replace(/\s+/g, ' ').toLowerCase()
const nameMatches = computed(() => norm(confirmName.value) === norm(acting.value?.org.name))

async function load() {
  const [o, e] = await Promise.all([api.get('/platform/organizations/'), api.get('/platform/events/')])
  orgs.value = o.data.organizations
  totals.value = o.data.totals
  events.value = e.data
}
function openAction(org, op) {
  acting.value = { org, op }
  reason.value = ''
  confirmName.value = ''
  error.value = ''
}
async function confirmAction() {
  busy.value = true
  error.value = ''
  const { org, op } = acting.value
  try {
    if (op === 'delete') {
      await api.delete(`/platform/organizations/${org.id}/`, { data: { confirm_name: confirmName.value, reason: reason.value } })
      toast(`${org.name} deleted`)
    } else {
      await api.post(`/platform/organizations/${org.id}/suspend/`, { reason: reason.value })
      toast(`${org.name} suspended`, { detail: 'Its people were signed out.' })
    }
    acting.value = null
    load()
  } catch (e) { error.value = errorText(e) } finally { busy.value = false }
}
async function reactivate(org) {
  try {
    await api.post(`/platform/organizations/${org.id}/reactivate/`, {})
    toast(`${org.name} reactivated`)
    load()
  } catch (e) { toast(errorText(e), { tone: 'bad' }) }
}
onMounted(load)
</script>
