<template>
  <div class="relative">
    <input :id="id" :value="modelValue" :type="shown ? 'text' : 'password'" class="input pr-11" :autocomplete="autocomplete"
           :required="required" maxlength="128" @input="emit('update:modelValue', $event.target.value)" />
    <button type="button" :aria-label="shown ? 'Hide password' : 'Show password'" :title="shown ? 'Hide' : 'Show'"
            class="absolute inset-y-0 right-1 my-auto flex h-9 w-9 items-center justify-center rounded-[10px] text-muted hover:bg-black/5 hover:text-ink"
            @click="shown = !shown">
      <EyeOff v-if="shown" :size="16" /><Eye v-else :size="16" />
    </button>
  </div>
</template>

<script setup>
import { Eye, EyeOff } from '@lucide/vue'
import { ref } from 'vue'

defineProps({
  id: { type: String, required: true },
  modelValue: { type: String, default: '' },
  autocomplete: { type: String, default: 'new-password' },
  required: { type: Boolean, default: true },
})
const emit = defineEmits(['update:modelValue'])
const shown = ref(false)
</script>
