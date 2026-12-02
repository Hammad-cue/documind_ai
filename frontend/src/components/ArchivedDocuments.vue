<template>
  <Modal :open="open" title="Archived documents" @close="emit('close')"
         description="Archived documents are hidden from everyone. Restore one, or delete it permanently with all its versions and files.">
    <div v-if="loading" class="space-y-2"><div v-for="i in 3" :key="i" class="shimmer h-12 rounded-[12px]" /></div>
    <p v-else-if="!docs.length" class="py-6 text-center text-sm text-muted">Nothing is archived.</p>
    <ul v-else class="max-h-[50vh] divide-y divide-line overflow-y-auto scroll-thin">
      <li v-for="d in docs" :key="d.id" class="py-3">
        <div class="flex flex-wrap items-center gap-3">
          <span class="min-w-0 flex-1">
            <span class="block truncate font-semibold">{{ d.title }}</span>
            <span class="block text-[13px] text-muted">Archived {{ fmtDate(d.archived_at) }}<span v-if="d.archived_by"> by {{ d.archived_by }}</span>
              · {{ d.versions }} version{{ d.versions === 1 ? '' : 's' }}<span v-if="d.size"> · {{ fmtSize(d.size) }}</span></span>
          </span>
          <button type="button" class="btn-ghost min-h-9" @click="restore(d)"><RotateCcw :size="15" />Restore</button>
          <button type="button" class="btn-danger min-h-9" @click="confirming = d; confirmTitle = ''"><Trash2 :size="15" />Delete</button>
        </div>
        <form v-if="confirming?.id === d.id" class="mt-3 space-y-2 rounded-[14px] bg-bad-soft/60 p-3" @submit.prevent="purge(d)">
          <label class="label" :for="`purge-${d.id}`">Type <b class="text-ink">{{ d.title }}</b> to delete it permanently</label>
          <div class="flex gap-2">
            <input :id="`purge-${d.id}`" v-model="confirmTitle" class="input" autocomplete="off" />
            <button class="btn-danger shrink-0" :disabled="norm(confirmTitle) !== norm(d.title)">Delete permanently</button>
          </div>
        </form>
      </li>
    </ul>
    <p v-if="error" class="mt-3 rounded-[14px] bg-bad-soft px-3.5 py-2.5 text-sm text-bad">{{ error }}</p>
  </Modal>
</template>

<script setup>
import { RotateCcw, Trash2 } from '@lucide/vue'
import { ref, watch } from 'vue'
import api, { errorText } from '../api'
import { fmtDate, fmtSize } from '../format'
import { toast } from '../toast'
import Modal from './Modal.vue'

const props = defineProps({ open: Boolean })
const emit = defineEmits(['close', 'changed'])
const docs = ref([])
const loading = ref(false)
const error = ref('')
const confirming = ref(null)
const confirmTitle = ref('')
const norm = s => (s || '').trim().replace(/\s+/g, ' ').toLowerCase()

async function load() {
  loading.value = true
  error.value = ''
  try { docs.value = (await api.get('/documents/archived/')).data } catch (e) { error.value = errorText(e) } finally { loading.value = false }
}
async function restore(d) {
  error.value = ''
  try {
    toast((await api.post(`/documents/${d.id}/restore/`)).data.detail)
    await load()
    emit('changed')
  } catch (e) { error.value = errorText(e) }
}
async function purge(d) {
  error.value = ''
  try {
    toast((await api.post(`/documents/${d.id}/delete-permanently/`, { confirm_title: confirmTitle.value })).data.detail)
    confirming.value = null
    await load()
  } catch (e) { error.value = errorText(e) }
}
watch(() => props.open, o => { if (o) load() })
</script>
