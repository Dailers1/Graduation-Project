<template>
  <div class="app-shell">
    <!-- Top Header -->
    <header class="topbar">
      <div class="brand">
        <div class="brand-dot"></div>
        <div>
          <div class="brand-title">基于多模态融合的无人机微小车辆流监测系统</div>
          <div class="brand-sub">UAV Multi-Modal Tiny Vehicle Flow Monitoring Platform · ByteTrack + Remote API</div>
        </div>
      </div>

      <nav class="nav-tabs">
        <button class="btn" :class="{ 'btn-active': activeTab === 'monitor' }" @click="activeTab = 'monitor'">
          实时监测大屏
        </button>
        <button class="btn" :class="{ 'btn-active': activeTab === 'connect' }" @click="activeTab = 'connect'">
          视频上传与 API 接入
        </button>
        <button
          class="btn"
          :class="{ 'btn-active': activeTab === 'history' }"
          @click="openHistoryTab"
        >
          历史记录与报表
        </button>
      </nav>
    </header>

    <!-- Tab 1: Live Monitoring Dashboard -->
    <main v-if="activeTab === 'monitor'" class="dashboard-layout">
      <!-- Left Main Column -->
      <section class="main-col">
        <!-- Quick Action Bar -->
        <div class="card action-bar">
          <div class="action-group">
            <button class="btn btn-primary" @click="startDemo('mock_day')">启动昼间演示</button>
            <button class="btn btn-primary" @click="startDemo('mock_night')">启动夜间红外演示</button>
            <button v-if="sessionId" class="btn" @click="togglePause">
              {{ paused ? '继续监测' : '暂停' }}
            </button>
            <button v-if="sessionId" class="btn" @click="resetCounters">清零计数</button>
            <button v-if="sessionId" class="btn btn-danger" @click="handleStop">结束并保存记录</button>
          </div>
          <div class="status-pill">
            <span class="badge" :class="sessionId ? 'badge-ok' : 'badge-warn'">
              {{ sessionId ? `运行中 #${sessionId}` : '待机' }}
            </span>
            <a
              v-if="sessionId"
              :href="getExportCsvUrl(sessionId)"
              target="_blank"
              class="btn"
            >
              导出 CSV
            </a>
          </div>
        </div>

        <!-- Video Canvas -->
        <VideoCanvas
          :frame-b64="frameB64"
          :fps="fps"
          :proc-ms="procMs"
          :detector-mode="config.detector_mode"
          :view-mode="config.view_mode"
          :error-msg="streamError"
          @update:view-mode="onViewModeChange"
          @line-drawn="onLineDrawn"
          @roi-drawn="onRoiDrawn"
        />

        <!-- ECharts -->
        <TrafficCharts
          :class-counts="stats.class_counts || []"
          :trend="stats.trend || []"
        />
      </section>

      <!-- Right Sidebar: KPIs, Controls, ROI & Alerts -->
      <aside class="side-col">
        <!-- KPI Grid -->
        <div class="kpi-grid">
          <div class="card kpi-card">
            <div class="kpi-label">当前在屏车辆</div>
            <div class="kpi-val accent">{{ stats.active_vehicles || 0 }}</div>
          </div>
          <div class="card kpi-card">
            <div class="kpi-label">累计独立车辆</div>
            <div class="kpi-val">{{ stats.unique_vehicles || 0 }}</div>
          </div>
          <div class="card kpi-card">
            <div class="kpi-label">正向越线 (IN)</div>
            <div class="kpi-val green">{{ stats.total_in || 0 }}</div>
          </div>
          <div class="card kpi-card">
            <div class="kpi-label">反向越线 (OUT)</div>
            <div class="kpi-val warn">{{ stats.total_out || 0 }}</div>
          </div>
        </div>

        <!-- Runtime Algorithm Controls -->
        <div class="card control-card">
          <div class="section-title">跟踪与推理参数（实时生效）</div>
          <div class="form-row">
            <label>推理后端模式</label>
            <select v-model="config.detector_mode" class="select" @change="syncConfig">
              <option value="mock">Mock 双模态演示流</option>
              <option value="remote_api">远程 GPU 推理 API</option>
              <option value="onnx">本地 ONNX Runtime</option>
            </select>
          </div>
          <div class="form-row">
            <label>检测置信度阈值: {{ config.conf_thresh.toFixed(2) }}</label>
            <input
              type="range"
              min="0.1"
              max="0.85"
              step="0.05"
              v-model.number="config.conf_thresh"
              @change="syncConfig"
            />
          </div>
          <div class="form-row">
            <label>ByteTrack 高分阈值: {{ config.track_thresh.toFixed(2) }}</label>
            <input
              type="range"
              min="0.2"
              max="0.85"
              step="0.05"
              v-model.number="config.track_thresh"
              @change="syncConfig"
            />
          </div>
          <div class="toggle-row">
            <label>
              <input type="checkbox" v-model="config.enable_gmc" @change="syncConfig" />
              开启 GMC 无人机运动补偿
            </label>
            <label>
              <input type="checkbox" v-model="config.show_trails" @change="syncConfig" />
              显示车辆运动轨迹尾迹
            </label>
          </div>
        </div>

        <!-- ROI Status -->
        <div class="card">
          <div class="section-title">ROI 区域密度与拥堵监测</div>
          <div v-if="(stats.roi_stats || []).length === 0" class="muted-tip">暂无监测区域</div>
          <div v-for="roi in stats.roi_stats || []" :key="roi.id" class="roi-item">
            <div class="roi-head">
              <b>{{ roi.name }}</b>
              <span class="badge" :class="roi.congested ? 'badge-danger' : 'badge-ok'">
                {{ roi.congested ? '拥堵预警' : '畅通' }}
              </span>
            </div>
            <div class="roi-meta">
              区域车辆: <b>{{ roi.vehicle_count }}</b> / {{ roi.threshold }} 辆 ·
              平均车速: <b>{{ roi.avg_speed_px }}</b> px/帧
            </div>
          </div>
        </div>

        <!-- Alerts -->
        <div class="card alert-card">
          <div class="section-title">实时告警日志</div>
          <div v-if="(stats.alerts || []).length === 0" class="muted-tip">
            当前道路运行平稳，暂无拥堵告警
          </div>
          <div v-for="(al, idx) in stats.alerts || []" :key="idx" class="alert-item">
            <span class="alert-time">{{ al.timestamp }}</span>
            <span>{{ al.message }}</span>
          </div>
        </div>
      </aside>
    </main>

    <!-- Tab 2: Video Upload & Remote GPU API Config -->
    <main v-else-if="activeTab === 'connect'" class="two-col-page">
      <div class="card">
        <div class="section-title">1. 配置云服务器推理 API（算法与展示解耦）</div>
        <p class="muted-tip">
          算法模型在 GPU 服务器训练好后，只需暴露一个 HTTP 推理接口，本地展示平台填写地址即可无缝接入。
        </p>
        <div class="form-row">
          <label>远程推理 API 地址（POST）</label>
          <input
            v-model="config.remote_api_url"
            class="input"
            placeholder="例如: http://your-gpu-server:9000/infer"
          />
        </div>
        <div class="form-row">
          <label>鉴权 Token（可选）</label>
          <input v-model="config.remote_api_key" class="input" placeholder="Bearer Token（无则留空）" />
        </div>
        <div class="form-row">
          <label>本地 ONNX 模型路径（可选，ONNX 模式使用）</label>
          <input v-model="config.onnx_model_path" class="input" placeholder="例如: weights/dual_yolo11.onnx" />
        </div>
        <div class="action-group" style="margin-top: 12px">
          <button class="btn btn-primary" @click="handleTestRemoteApi">测试远程 API 连通性</button>
          <button class="btn" @click="syncConfig">应用到当前监测任务</button>
        </div>
        <div v-if="apiTestMsg" class="api-test-msg">{{ apiTestMsg }}</div>

        <div class="contract-box">
          <div class="contract-title">标准远程推理 API 协议（服务器端只需按此格式返回）：</div>
          <pre>POST /infer
Request JSON:
{
  "rgb_b64": "&lt;JPEG Base64&gt;",
  "ir_b64": "&lt;JPEG Base64 或 null&gt;",
  "conf_thresh": 0.25
}

Response JSON:
{
  "detections": [
    {"bbox": [x1, y1, x2, y2], "score": 0.91, "class_id": 0, "class_name": "car"}
  ]
}</pre>
        </div>
      </div>

      <div class="card">
        <div class="section-title">2. 上传双模态视频（RGB + 可选红外 IR）</div>
        <p class="muted-tip">
          支持上传 RGBT-Tiny / VTUAV 等配对视频，也支持仅上传单路 RGB 航拍视频。
        </p>
        <div class="form-row">
          <label>任务名称</label>
          <input v-model="uploadForm.name" class="input" placeholder="例如: RGBT-Tiny 夜间高速车流测试" />
        </div>
        <div class="form-row">
          <label>可见光视频 (RGB) *</label>
          <input type="file" accept="video/*" class="input" @change="(e) => (uploadForm.rgbFile = e.target.files[0])" />
        </div>
        <div class="form-row">
          <label>热红外视频 (IR，可选)</label>
          <input type="file" accept="video/*" class="input" @change="(e) => (uploadForm.irFile = e.target.files[0])" />
        </div>
        <div class="form-row">
          <label>启动后使用的推理模式</label>
          <select v-model="uploadForm.detectorMode" class="select">
            <option value="remote_api">远程 GPU 推理 API</option>
            <option value="onnx">本地 ONNX 模型</option>
            <option value="mock">仅播放画面（无检测）</option>
          </select>
        </div>
        <button class="btn btn-primary" style="margin-top: 12px" :disabled="uploading" @click="handleUpload">
          {{ uploading ? '上传中...' : '上传并开始监测' }}
        </button>
      </div>
    </main>

    <!-- Tab 3: History & CSV Export -->
    <main v-else class="card">
      <div class="history-header">
        <div class="section-title" style="margin: 0">历史监测任务与统计报表</div>
        <button class="btn" @click="refreshHistory">刷新列表</button>
      </div>

      <div class="table-wrap">
        <table class="history-table">
          <thead>
            <tr>
              <th>任务 ID</th>
              <th>任务名称</th>
              <th>数据源</th>
              <th>推理模式</th>
              <th>状态</th>
              <th>独立车辆</th>
              <th>IN / OUT</th>
              <th>创建时间</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="historyList.length === 0">
              <td colspan="9" style="text-align: center; color: var(--text-muted); padding: 24px">
                暂无历史监测记录，请先在「实时监测大屏」启动一次监测任务。
              </td>
            </tr>
            <tr v-for="item in historyList" :key="item.id">
              <td><code>{{ item.id }}</code></td>
              <td>{{ item.name }}</td>
              <td>{{ item.source_type }}</td>
              <td>{{ item.detector_mode }}</td>
              <td>
                <span class="badge" :class="item.status === 'completed' ? 'badge-ok' : 'badge-warn'">
                  {{ item.status === 'completed' ? '已完成' : '进行中' }}
                </span>
              </td>
              <td>{{ item.unique_vehicles }}</td>
              <td>{{ item.total_in }} / {{ item.total_out }}</td>
              <td>{{ item.created_at }}</td>
              <td class="action-group">
                <a :href="getExportCsvUrl(item.id)" target="_blank" class="btn">导出 CSV</a>
                <button class="btn btn-danger" @click="handleDeleteHistory(item.id)">删除</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </main>
  </div>
</template>

<script setup>
import { onBeforeUnmount, reactive, ref } from 'vue'
import VideoCanvas from './components/VideoCanvas.vue'
import TrafficCharts from './components/TrafficCharts.vue'
import {
  createMockSession,
  createStreamSocket,
  deleteSession,
  getExportCsvUrl,
  listSessions,
  stopSession,
  testRemoteApi,
  updateSessionConfig,
  uploadVideoSession,
} from './api/client'

const activeTab = ref('monitor')
const sessionId = ref('')
const paused = ref(false)
const frameB64 = ref('')
const fps = ref(0)
const procMs = ref(0)
const streamError = ref('')
const stats = ref({})
const historyList = ref([])
const apiTestMsg = ref('')
const uploading = ref(false)

let socket = null

const config = reactive({
  detector_mode: 'mock',
  remote_api_url: '',
  remote_api_key: '',
  onnx_model_path: '',
  conf_thresh: 0.25,
  track_thresh: 0.5,
  enable_gmc: true,
  view_mode: 'fused',
  show_trails: true,
  night_mode: false,
  lines: [{ id: 'line-1', name: '主干道计数线', p1: [0.5, 0.25], p2: [0.5, 0.75] }],
  rois: [
    {
      id: 'roi-1',
      name: '核心监测区',
      polygon: [
        [0.22, 0.28],
        [0.78, 0.28],
        [0.78, 0.72],
        [0.22, 0.72],
      ],
      congestion_threshold: 10,
    },
  ],
})

const uploadForm = reactive({
  name: '双模态视频车流监测',
  rgbFile: null,
  irFile: null,
  detectorMode: 'remote_api',
})

function closeSocket() {
  if (socket) {
    socket.close()
    socket = null
  }
}

function connectStream(id) {
  closeSocket()
  socket = createStreamSocket(id)
  socket.onmessage = (event) => {
    const data = JSON.parse(event.data)
    if (data.closed) {
      streamError.value = data.error || '监测流已关闭'
      return
    }
    frameB64.value = data.frame_b64 || ''
    fps.value = data.fps || 0
    procMs.value = data.proc_ms || 0
    streamError.value = data.error || ''
    stats.value = data.stats || {}
  }
  socket.onerror = () => {
    streamError.value = 'WebSocket 连接失败，请确认 FastAPI 后端 (端口 8000) 已启动'
  }
}

async function startDemo(sourceType) {
  if (sessionId.value) {
    await handleStop()
  }
  config.detector_mode = 'mock'
  config.night_mode = sourceType === 'mock_night'
  const res = await createMockSession({
    name: sourceType === 'mock_night' ? '夜间红外双模态车流演示' : '昼间双模态车流演示',
    source_type: sourceType,
    config: { ...config },
  })
  sessionId.value = res.session_id
  paused.value = false
  activeTab.value = 'monitor'
  connectStream(res.session_id)
}

async function syncConfig() {
  if (!sessionId.value) return
  try {
    await updateSessionConfig(sessionId.value, { ...config })
  } catch (err) {
    streamError.value = `配置更新失败: ${err.message}`
  }
}

function onViewModeChange(mode) {
  config.view_mode = mode
  syncConfig()
}

function onLineDrawn({ p1, p2 }) {
  config.lines = [{ id: 'line-1', name: '自定义计数线', p1, p2 }]
  syncConfig()
}

function onRoiDrawn({ polygon }) {
  config.rois = [
    {
      id: 'roi-1',
      name: '自定义监测区',
      polygon,
      congestion_threshold: 8,
    },
  ]
  syncConfig()
}

function togglePause() {
  paused.value = !paused.value
  if (socket && socket.readyState === WebSocket.OPEN) {
    socket.send(JSON.stringify({ action: paused.value ? 'pause' : 'resume' }))
  }
}

function resetCounters() {
  if (socket && socket.readyState === WebSocket.OPEN) {
    socket.send(JSON.stringify({ action: 'reset' }))
  }
}

async function handleStop() {
  closeSocket()
  if (sessionId.value) {
    try {
      await stopSession(sessionId.value)
    } catch {
      // ignore if already stopped
    }
    sessionId.value = ''
    paused.value = false
  }
}

async function handleTestRemoteApi() {
  apiTestMsg.value = '正在测试连通性...'
  const res = await testRemoteApi(config.remote_api_url, config.remote_api_key)
  apiTestMsg.value = res.ok ? `✅ ${res.message}` : `❌ ${res.message}`
}

async function handleUpload() {
  if (!uploadForm.rgbFile) {
    alert('请至少选择一个可见光视频文件 (RGB)')
    return
  }
  uploading.value = true
  try {
    if (sessionId.value) await handleStop()
    const fd = new FormData()
    fd.append('name', uploadForm.name || '视频监测任务')
    fd.append('detector_mode', uploadForm.detectorMode)
    fd.append('remote_api_url', config.remote_api_url)
    fd.append('rgb_video', uploadForm.rgbFile)
    if (uploadForm.irFile) fd.append('ir_video', uploadForm.irFile)

    const res = await uploadVideoSession(fd)
    config.detector_mode = uploadForm.detectorMode
    sessionId.value = res.session_id
    activeTab.value = 'monitor'
    connectStream(res.session_id)
  } catch (err) {
    alert(`上传失败: ${err.message}`)
  } finally {
    uploading.value = false
  }
}

async function refreshHistory() {
  historyList.value = await listSessions()
}

function openHistoryTab() {
  activeTab.value = 'history'
  refreshHistory()
}

async function handleDeleteHistory(id) {
  await deleteSession(id)
  await refreshHistory()
}

onBeforeUnmount(() => {
  closeSocket()
})
</script>

<style scoped>
.app-shell {
  max-width: 1560px;
  margin: 0 auto;
  padding: 16px 20px 32px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.topbar {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  padding: 12px 18px;
  border-radius: 14px;
  background: rgba(17, 27, 46, 0.92);
  border: 1px solid var(--border);
}

.brand {
  display: flex;
  align-items: center;
  gap: 12px;
}

.brand-dot {
  width: 12px;
  height: 12px;
  border-radius: 50%;
  background: var(--accent);
  box-shadow: 0 0 12px var(--accent);
}

.brand-title {
  font-size: 17px;
  font-weight: 700;
}

.brand-sub {
  font-size: 12px;
  color: var(--text-muted);
}

.nav-tabs {
  display: flex;
  gap: 8px;
}

.dashboard-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 360px;
  gap: 16px;
  align-items: start;
}

@media (max-width: 1180px) {
  .dashboard-layout {
    grid-template-columns: 1fr;
  }
}

.main-col, .side-col {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.action-bar {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  padding: 12px 14px;
}

.action-group, .status-pill {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.kpi-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}

.kpi-card {
  padding: 12px 14px;
}

.kpi-label {
  font-size: 12px;
  color: var(--text-muted);
}

.kpi-val {
  font-size: 26px;
  font-weight: 700;
  margin-top: 4px;
}

.kpi-val.accent { color: var(--accent); }
.kpi-val.green { color: var(--accent-2); }
.kpi-val.warn { color: var(--warn); }

.section-title {
  font-size: 14px;
  font-weight: 600;
  margin-bottom: 10px;
}

.form-row {
  display: flex;
  flex-direction: column;
  gap: 5px;
  margin-bottom: 10px;
  font-size: 12px;
  color: var(--text-muted);
}

.toggle-row {
  display: flex;
  flex-direction: column;
  gap: 8px;
  font-size: 13px;
}

.toggle-row label {
  display: flex;
  align-items: center;
  gap: 8px;
  cursor: pointer;
}

.roi-item {
  padding: 8px 10px;
  border-radius: 8px;
  background: #0c1426;
  border: 1px solid var(--border);
  margin-bottom: 8px;
}

.roi-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 13px;
}

.roi-meta {
  margin-top: 4px;
  font-size: 12px;
  color: var(--text-muted);
}

.alert-card {
  max-height: 240px;
  overflow-y: auto;
}

.alert-item {
  font-size: 12px;
  padding: 6px 8px;
  border-left: 3px solid var(--warn);
  background: rgba(245, 158, 11, 0.08);
  border-radius: 4px;
  margin-bottom: 6px;
  display: flex;
  gap: 8px;
}

.alert-time {
  color: var(--warn);
  font-weight: 600;
  white-space: nowrap;
}

.muted-tip {
  font-size: 12px;
  color: var(--text-muted);
  margin: 0 0 10px;
}

.two-col-page {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16px;
}

@media (max-width: 960px) {
  .two-col-page {
    grid-template-columns: 1fr;
  }
}

.contract-box {
  margin-top: 16px;
  padding: 12px;
  border-radius: 8px;
  background: #080e1c;
  border: 1px solid var(--border);
}

.contract-title {
  font-size: 12px;
  color: var(--accent);
  margin-bottom: 6px;
}

.contract-box pre {
  margin: 0;
  font-size: 12px;
  color: #cbd5e1;
  overflow-x: auto;
}

.api-test-msg {
  margin-top: 10px;
  font-size: 13px;
}

.history-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 14px;
}

.table-wrap {
  overflow-x: auto;
}

.history-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}

.history-table th, .history-table td {
  text-align: left;
  padding: 10px 12px;
  border-bottom: 1px solid var(--border);
}

.history-table th {
  color: var(--text-muted);
  font-weight: 600;
}
</style>
