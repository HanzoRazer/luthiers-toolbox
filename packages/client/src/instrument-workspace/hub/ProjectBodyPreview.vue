<!--
  Saved J-45 body for the Instrument Hub Body stage.

  The server resolves the stored perimeter. This panel only asks for the
  loaded project id and renders what comes back. A refusal is shown as the
  server's reason. It is never replaced with an unscoped outline.
-->
<template>
  <section
    class="pbp"
    aria-label="Saved body outline"
  >
    <h3 class="pbp-title">
      Saved body
    </h3>
    <p
      v-if="loading"
      class="pbp-status"
    >
      Loading saved body…
    </p>
    <p
      v-else-if="failure"
      class="pbp-error"
      role="alert"
    >
      {{ failure.reason }}
    </p>
    <div
      v-else-if="preview"
      class="pbp-result"
    >
      <p class="pbp-label">
        {{ sourceLabel }}
      </p>
      <img
        v-if="figureSrc"
        class="pbp-figure"
        :src="figureSrc"
        alt="Saved body perimeter and soundhole"
      >
      <dl class="pbp-facts">
        <div>
          <dt>Soundhole</dt>
          <dd>{{ soundholeText }}</dd>
        </div>
        <div>
          <dt>Outline</dt>
          <dd>{{ contourText }}</dd>
        </div>
      </dl>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import {
  previewProjectBody,
  ProjectBodyPreviewError,
  type ProjectBodyPreviewGeometry,
} from '@/api/projects'

const props = defineProps<{
  projectId: string
  savedGeometry: unknown
}>()

const SOURCE_LABELS: Record<string, string> = {
  drawing: 'Brunel v5 drawing',
  edited_from_drawing: 'Edited from Brunel v5',
}

const loading = ref(true)
const preview = ref<ProjectBodyPreviewGeometry | null>(null)
const failure = ref<ProjectBodyPreviewError | null>(null)

let generation = 0
let active = true

onUnmounted(() => {
  active = false
  generation += 1
})

function savedToken(value: unknown): string {
  try {
    return JSON.stringify(value) ?? ''
  } catch {
    return ''
  }
}

watch(
  () => `${props.projectId}\n${savedToken(props.savedGeometry)}`,
  () => {
    void loadPreview()
  },
  { immediate: true },
)

async function loadPreview(): Promise<void> {
  const gen = ++generation
  const projectId = props.projectId
  preview.value = null
  failure.value = null
  loading.value = true
  try {
    const result = await previewProjectBody(projectId)
    if (!active || gen !== generation || props.projectId !== projectId) return
    preview.value = result
  } catch (err) {
    if (!active || gen !== generation || props.projectId !== projectId) return
    failure.value = err instanceof ProjectBodyPreviewError
      ? err
      : new ProjectBodyPreviewError(
          0,
          null,
          err instanceof Error && err.message ? err.message : 'The saved body could not be loaded.',
        )
  } finally {
    if (active && gen === generation) loading.value = false
  }
}

const sourceLabel = computed(() => {
  const status = preview.value?.geometry_source?.status
  if (!status) return 'Stored body geometry'
  return SOURCE_LABELS[status] ?? 'Stored body geometry'
})

const figureSrc = computed(() => {
  const svg = preview.value?.svg
  if (!svg) return ''
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`
})

function millimetres(value: number): string {
  return value.toFixed(1)
}

const soundholeText = computed(() => {
  const hole = preview.value?.soundhole
  const center = hole?.center
  if (!hole || !center) return 'Not returned'
  return `${millimetres(center.x)} mm, ${millimetres(center.y)} mm, diameter ${millimetres(hole.diameter_mm)} mm`
})

const contourText = computed(() => {
  const body = preview.value
  if (!body) return ''
  const count = body.vertex_count == null ? `${body.point_count} points` : `${body.vertex_count} vertices`
  const arcs = body.arc_count == null ? '' : `, ${body.arc_count} arcs`
  return `${count}${arcs}, ${millimetres(body.width_mm)} × ${millimetres(body.length_mm)} mm`
})
</script>

<style scoped>
.pbp {
  display: flex;
  flex-direction: column;
  gap: 0.6rem;
  padding: 0.9rem 1rem;
  background: var(--color-background-secondary);
  border-radius: 0.5rem;
}
.pbp-title {
  margin: 0;
  font-size: 0.75rem;
  font-weight: 600;
  letter-spacing: 0.04em;
  text-transform: uppercase;
  color: var(--color-text-secondary);
}
.pbp-status { margin: 0; font-size: 0.85rem; color: var(--color-text-secondary); }
.pbp-error { margin: 0; font-size: 0.85rem; color: var(--color-text-danger); }
.pbp-label { margin: 0; font-size: 0.95rem; font-weight: 600; }
.pbp-figure {
  width: 100%;
  max-width: 22rem;
  height: auto;
  background: #fff;
  border: 0.5px solid var(--color-border-tertiary);
  border-radius: 0.35rem;
}
.pbp-facts { display: flex; flex-direction: column; gap: 0.35rem; margin: 0; }
.pbp-facts div { display: flex; justify-content: space-between; gap: 1rem; font-size: 0.82rem; }
.pbp-facts dt { color: var(--color-text-secondary); }
.pbp-facts dd { margin: 0; font-family: var(--font-mono, monospace); }
</style>
