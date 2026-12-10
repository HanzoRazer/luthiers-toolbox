<script setup lang="ts">
/**
 * One explicit preview of an already-generated operation.
 * The player mounts only after Preview toolpath, paused, and only for the
 * program captured at that click. A later result, a refused result, or
 * leaving the operation closes it. Units come from one G20 or G21 word.
 */
import { computed, onBeforeUnmount, ref, watch } from "vue";
import ToolpathPlayer from "@/components/cam/ToolpathPlayer.vue";
import { useToolpathPlayerStore } from "@/stores/useToolpathPlayerStore";

const props = defineProps<{
  operation: string;
  gcode: string;
  resultToken: number;
}>();

const store = useToolpathPlayerStore();
const open = ref(false);
const playerKey = ref(0);
const capturedGcode = ref("");
const capturedUnits = ref<"mm" | "inch" | null>(null);

/**
 * Read every complete G word (letter G, then its whole number) after removing
 * comments. Words may be packed (`G20X1`, `N10G21`) or spaced (`G 21`).
 * Units come only from the values 20 and 21; any mix of the two gives null.
 * A G word with a fractional value (G20.1, G91.1, G38.2) is listed apart:
 * the simulator (app/util/gcode/simulator.py) rounds G values to whole
 * numbers, so it would run G20.1 as G20 and G91.1 as G91. Preview refuses
 * such a program rather than show a path in the wrong units or mode.
 */
function readProgram(gcode: string): { units: "mm" | "inch" | null; decimalGWords: string[] } {
  const stripped = gcode
    .replace(/\([^)]*\)/g, " ")
    .replace(/;.*$/gm, " ");
  const kinds = new Set<"mm" | "inch">();
  const decimals = new Set<string>();
  for (const word of stripped.matchAll(/G\s*([+-]?(?:\d+\.?\d*|\.\d+))/gi)) {
    const value = Number(word[1]);
    if (!Number.isInteger(value)) decimals.add(`G${word[1]}`);
    else if (value === 20) kinds.add("inch");
    else if (value === 21) kinds.add("mm");
  }
  return {
    units: kinds.size === 1 ? (kinds.has("mm") ? "mm" : "inch") : null,
    decimalGWords: [...decimals],
  };
}

const program = computed(() => readProgram(props.gcode));
const units = computed(() => program.value.units);

const unavailableReason = computed(() => {
  if (!props.gcode.trim()) return "Generate OP10 before previewing the toolpath.";
  if (program.value.decimalGWords.length) {
    return `This program uses ${program.value.decimalGWords.join(", ")}. The simulator reads `
      + "decimal G codes as whole numbers, so the preview could show the wrong units or mode.";
  }
  if (units.value === null) {
    return "This program does not state a single G20 or G21, so simulation units are not known.";
  }
  return "";
});

function close() {
  if (!open.value && !capturedGcode.value) return;
  open.value = false;
  capturedGcode.value = "";
  capturedUnits.value = null;
  store.dispose();
}

function preview() {
  const resolved = units.value;
  if (unavailableReason.value || resolved === null) return;
  store.dispose();
  capturedGcode.value = props.gcode;
  capturedUnits.value = resolved;
  playerKey.value += 1;
  open.value = true;
}

function retry() {
  if (!capturedGcode.value || capturedUnits.value === null) return;
  store.dispose();
  playerKey.value += 1;
}

watch(
  () => [props.resultToken, props.gcode, props.operation] as const,
  () => close(),
);

onBeforeUnmount(() => {
  if (open.value) store.dispose();
});
</script>

<template>
  <section
    class="cop"
    data-testid="cam-operation-playback"
  >
    <p class="cop-status">
      Simulation only. This does not approve a machine, setup, toolpath, or release.
    </p>
    <p
      v-if="unavailableReason"
      class="cop-reason"
      data-testid="playback-unavailable"
    >
      {{ unavailableReason }}
    </p>
    <div class="cop-actions">
      <button
        type="button"
        class="cop-btn"
        data-testid="preview-toolpath"
        :disabled="!!unavailableReason"
        @click="preview"
      >
        Preview toolpath
      </button>
      <button
        v-if="open"
        type="button"
        class="cop-btn"
        data-testid="retry-simulation"
        @click="retry"
      >
        Retry simulation
      </button>
    </div>
    <ToolpathPlayer
      v-if="open && capturedUnits"
      :key="playerKey"
      :gcode="capturedGcode"
      :units="capturedUnits"
      :auto-play="false"
      height="280px"
    />
  </section>
</template>

<style scoped>
.cop {
  flex: 0 0 auto;
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 8px;
  border-bottom: 1px solid var(--w3);
  background: var(--w1);
}
.cop-status,
.cop-reason {
  margin: 0;
  font-family: var(--mono);
  font-size: 9px;
  letter-spacing: .3px;
  line-height: 1.45;
}
.cop-status { color: var(--dim); }
.cop-reason { color: var(--br2); }
.cop-actions { display: flex; gap: 6px; }
.cop-btn {
  padding: 7px 16px;
  background: none;
  border: 1px solid var(--br3);
  border-radius: 3px;
  color: var(--br2);
  font-family: var(--mono);
  font-size: 9px;
  letter-spacing: .5px;
  text-transform: uppercase;
  cursor: pointer;
}
.cop-btn:disabled { opacity: .4; cursor: not-allowed; }
</style>
