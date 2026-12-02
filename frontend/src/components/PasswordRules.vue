<template>
  <div class="rounded-[14px] bg-white/55 px-3.5 py-3 text-[13px]" aria-live="polite">
    <ul class="space-y-1.5">
      <li v-for="r in rules" :key="r.key" class="flex items-start gap-2" :class="r.state === 'ok' ? 'text-ok' : r.state === 'bad' ? 'text-bad' : 'text-muted'">
        <Check v-if="r.state === 'ok'" :size="15" class="mt-px shrink-0" aria-hidden="true" />
        <X v-else-if="r.state === 'bad'" :size="15" class="mt-px shrink-0" aria-hidden="true" />
        <span v-else class="mt-[5px] ml-[4px] mr-[3px] h-1.5 w-1.5 shrink-0 rounded-full bg-current" aria-hidden="true" />
        <span>{{ r.text }}</span>
      </li>
    </ul>
    <p class="mt-2 text-xs text-muted">Tip: a few unrelated words make a strong password you can remember. Capitals, digits and symbols are not required.</p>
  </div>
</template>

<script setup>
// The rules follow NIST SP 800-63B: a minimum length and a check against common and guessable passwords, with no
// forced character mix. Length and matching are checked here; the rest is asked of the server, which applies the
// same rules when the password is saved.
import { Check, X } from '@lucide/vue'
import { computed, ref, watch } from 'vue'
import api from '../api'

const MIN = 15
const props = defineProps({
  password: { type: String, default: '' },
  confirm: { type: String, default: null },        // null: no confirmation field
  context: { type: Object, default: () => ({}) },  // username, email, names, organization_name
})
const emit = defineEmits(['update:valid'])

const server = ref({ state: 'idle', problems: [] })
let timer = null
let seq = 0
watch(() => [props.password, JSON.stringify(props.context)], () => {
  clearTimeout(timer)
  if (props.password.length < MIN) { server.value = { state: 'idle', problems: [] }; return }
  server.value = { state: 'checking', problems: [] }
  const mine = ++seq
  timer = setTimeout(async () => {
    try {
      const { data } = await api.post('/auth/password/check/', { password: props.password, ...props.context })
      if (mine === seq) server.value = { state: data.ok ? 'ok' : 'bad', problems: data.problems }
    } catch {
      if (mine === seq) server.value = { state: 'unknown', problems: [] }   // the server re-checks on save anyway
    }
  }, 450)
})

const rules = computed(() => {
  const long = props.password.length >= MIN
  const other = server.value.problems.filter(p => !/at least \d+ characters/.test(p))
  const list = [
    { key: 'len', state: !props.password ? 'todo' : long ? 'ok' : 'bad',
      text: long ? `At least ${MIN} characters` : `At least ${MIN} characters (${props.password.length} so far)` },
    { key: 'common', state: !long ? 'todo' : server.value.state === 'ok' ? 'ok' : server.value.state === 'bad' ? 'bad' : 'todo',
      text: server.value.state === 'checking' ? 'Checking it isn’t a common or guessable password…'
        : other[0] || 'Not a common password, and not built around your name or the app’s' },
  ]
  if (props.confirm !== null) {
    list.push({ key: 'match', state: !props.confirm ? 'todo' : props.confirm === props.password ? 'ok' : 'bad',
      text: props.confirm && props.confirm !== props.password ? 'The two passwords don’t match' : 'Both passwords match' })
  }
  return list
})

const valid = computed(() => props.password.length >= MIN && server.value.state !== 'bad'
  && server.value.state !== 'checking' && (props.confirm === null || props.confirm === props.password))
watch(valid, v => emit('update:valid', v), { immediate: true })
</script>
