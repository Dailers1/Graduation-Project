<template>
  <div class="video-panel card">
    <div class="video-toolbar">
      <div class="toolbar-group">
        <button
          v-for="mode in viewModes"
          :key="mode.value"
          class="btn"
          :class="{ 'btn-active': viewMode === mode.value }"
          @click="$emit('update:viewMode', mode.value)"
        >
          {{ mode.label }}
        </button>
      </div>
      <div class="toolbar-group">
        <button
          class="btn"
          :class="{ 'btn-active': drawMode === 'line' }"
          @click="toggleDrawMode('line')"
        >
          {{ drawMode === 'line' ? '点击画布选2点...' : '绘制计数线' }}
        </button>
        <button
          class="btn"
          :class="{ 'btn-active': drawMode === 'roi' }"
          @click="toggleDrawMode('roi')"
        >
          {{ drawMode === 'roi' ? `点击选4点(${draftPoints.length}/4)` : '绘制ROI区' }}
        </button>
        <button v-if="drawMode" class="btn btn-danger" @click="cancelDraw">取消</button>
      </div>
    </div>

    <div class="canvas-wrapper" ref="wrapperRef" @click="handleCanvasClick">
      <img v-if="frameSrc" :src="frameSrc" class="video-frame" alt="UAV live stream" draggable="false" />
      <div v-else class="empty-stage">
        <div class="empty-title">无人机多模态车流监测画布</div>
        <div class="empty-sub">点击上方「启动昼间演示 / 启动夜间红外演示」或上传双模态视频开始实时监测</div>
      </div>

      <!-- Interactive draft SVG overlay while drawing counting line or ROI -->
      <svg v-if="drawMode && draftPoints.length" class="draw-overlay" viewBox="0 0 100 100" preserveAspectRatio="none">
        <polyline
          :points="draftPoints.map((p) => `${p[0] * 100},${p[1] * 100}`).join(' ')"
          fill="none"
          :stroke="drawMode === 'line' ? '#34d399' : '#f59e0b'"
          stroke-width="0.6"
          stroke-dasharray="1.5 1"
        />
        <circle
          v-for="(pt, idx) in draftPoints"
          :key="idx"
          :cx="pt[0] * 100"
          :cy="pt[1] * 100"
          r="1.1"
          :fill="drawMode === 'line' ? '#34d399' : '#f59e0b'"
        />
      </svg>

      <!-- Live HUD -->
      <div v-if="frameSrc" class="hud-bar">
        <span>FPS: <b>{{ fps }}</b></span>
        <span>处理耗时: <b>{{ procMs }} ms</b></span>
        <span>推理模式: <b>{{ modeLabel }}</b></span>
      </div>
    </div>

    <div v-if="errorMsg" class="error-banner">
      {{ errorMsg }}
    </div>
  </div>
</template>

<script setup>
import { computed, ref } from 'vue'

const props = defineProps({
  frameB64: { type: String, default: '' },
  fps: { type: Number, default: 0 },
  procMs: { type: Number, default: 0 },
  detectorMode: { type: String, default: 'mock' },
  viewMode: { type: String, default: 'fused' },
  errorMsg: { type: String, default: '' },
})

const emit = defineEmits(['update:viewMode', 'line-drawn', 'roi-drawn'])

const viewModes = [
  { value: 'fused', label: '融合视图' },
  { value: 'rgb', label: '可见光 RGB' },
  { value: 'ir', label: '热红外 IR' },
  { value: 'split', label: '双模态分屏' },
]

const modeLabel = computed(() => {
  const map = {
    mock: 'Mock 模拟流',
    remote_api: '远程 GPU API',
    onnx: '本地 ONNX',
  }
  return map[props.detectorMode] || props.detectorMode
})

const frameSrc = computed(() => (props.frameB64 ? `data:image/jpeg;base64,${props.frameB64}` : ''))

const wrapperRef = ref(null)
const drawMode = ref('')
const draftPoints = ref([])

function toggleDrawMode(mode) {
  if (drawMode.value === mode) {
    cancelDraw()
    return
  }
  drawMode.value = mode
  draftPoints.value = []
}

function cancelDraw() {
  drawMode.value = ''
  draftPoints.value = []
}

function handleCanvasClick(event) {
  if (!drawMode.value || !wrapperRef.value) return
  const rect = wrapperRef.value.getBoundingClientRect()
  const nx = Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width))
  const ny = Math.max(0, Math.min(1, (event.clientY - rect.top) / rect.height))
  draftPoints.value.push([Number(nx.toFixed(4)), Number(ny.toFixed(4))])

  if (drawMode.value === 'line' && draftPoints.value.length === 2) {
    emit('line-drawn', { p1: draftPoints.value[0], p2: draftPoints.value[1] })
    cancelDraw()
  } else if (drawMode.value === 'roi' && draftPoints.value.length === 4) {
    emit('roi-drawn', { polygon: [...draftPoints.value] })
    cancelDraw()
  }
}
</script>

<style scoped>
.video-panel {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.video-toolbar {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
}

.toolbar-group {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.canvas-wrapper {
  position: relative;
  width: 100%;
  aspect-ratio: 16 / 9;
  background: #060b16;
  border: 1px solid var(--border);
  border-radius: 10px;
  overflow: hidden;
  cursor: crosshair;
  user-select: none;
}

.video-frame {
  width: 100%;
  height: 100%;
  object-fit: contain;
  display: block;
}

.empty-stage {
  height: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  color: var(--text-muted);
  padding: 20px;
  text-align: center;
}

.empty-title {
  font-size: 18px;
  font-weight: 600;
  color: var(--text-main);
}

.empty-sub {
  font-size: 13px;
}

.draw-overlay {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  pointer-events: none;
}

.hud-bar {
  position: absolute;
  left: 10px;
  bottom: 10px;
  display: flex;
  gap: 14px;
  padding: 5px 12px;
  border-radius: 8px;
  background: rgba(9, 15, 29, 0.78);
  border: 1px solid rgba(34, 211, 238, 0.35);
  font-size: 12px;
  color: #cbd5e1;
}

.hud-bar b {
  color: var(--accent);
}

.error-banner {
  padding: 8px 12px;
  border-radius: 8px;
  background: rgba(245, 158, 11, 0.14);
  border: 1px solid rgba(245, 158, 11, 0.4);
  color: #fcd34d;
  font-size: 12px;
}
</style>
