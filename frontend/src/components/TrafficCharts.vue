<template>
  <div class="charts-grid">
    <div class="card chart-card">
      <div class="chart-title">分车型累计统计（独立 Track ID）</div>
      <div ref="barEl" class="chart-box"></div>
    </div>
    <div class="card chart-card">
      <div class="chart-title">实时车流趋势（在屏车辆 vs 累计越线流量）</div>
      <div ref="lineEl" class="chart-box"></div>
    </div>
  </div>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts'

const props = defineProps({
  classCounts: { type: Array, default: () => [] },
  trend: { type: Array, default: () => [] },
})

const barEl = ref(null)
const lineEl = ref(null)
let barChart = null
let lineChart = null

function initCharts() {
  if (barEl.value) {
    barChart = echarts.init(barEl.value)
  }
  if (lineEl.value) {
    lineChart = echarts.init(lineEl.value)
  }
  updateCharts()
}

function updateCharts() {
  if (barChart) {
    const labels = props.classCounts.map((c) => c.label)
    const values = props.classCounts.map((c) => c.count)
    barChart.setOption({
      backgroundColor: 'transparent',
      tooltip: { trigger: 'axis' },
      grid: { left: 36, right: 16, top: 18, bottom: 28 },
      xAxis: {
        type: 'category',
        data: labels.length ? labels : ['小汽车', '卡车', '公交车', '面包车', '货车'],
        axisLabel: { color: '#9fb3d1', fontSize: 12 },
        axisLine: { lineStyle: { color: '#243554' } },
      },
      yAxis: {
        type: 'value',
        minInterval: 1,
        axisLabel: { color: '#9fb3d1', fontSize: 11 },
        splitLine: { lineStyle: { color: '#1b2944' } },
      },
      series: [
        {
          type: 'bar',
          barWidth: '46%',
          data: values.length ? values : [0, 0, 0, 0, 0],
          itemStyle: {
            borderRadius: [6, 6, 0, 0],
            color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
              { offset: 0, color: '#22d3ee' },
              { offset: 1, color: '#2563eb' },
            ]),
          },
        },
      ],
    })
  }

  if (lineChart) {
    const times = props.trend.map((t) => t.time)
    const active = props.trend.map((t) => t.active)
    const totalFlow = props.trend.map((t) => t.total_flow)
    lineChart.setOption({
      backgroundColor: 'transparent',
      tooltip: { trigger: 'axis' },
      legend: {
        top: 0,
        textStyle: { color: '#9fb3d1', fontSize: 11 },
      },
      grid: { left: 38, right: 38, top: 30, bottom: 26 },
      xAxis: {
        type: 'category',
        data: times,
        axisLabel: { color: '#9fb3d1', fontSize: 11 },
        axisLine: { lineStyle: { color: '#243554' } },
      },
      yAxis: [
        {
          type: 'value',
          name: '在屏',
          minInterval: 1,
          nameTextStyle: { color: '#22d3ee', fontSize: 11 },
          axisLabel: { color: '#9fb3d1', fontSize: 11 },
          splitLine: { lineStyle: { color: '#1b2944' } },
        },
        {
          type: 'value',
          name: '累计',
          minInterval: 1,
          nameTextStyle: { color: '#34d399', fontSize: 11 },
          axisLabel: { color: '#9fb3d1', fontSize: 11 },
          splitLine: { show: false },
        },
      ],
      series: [
        {
          name: '在屏车辆',
          type: 'line',
          smooth: true,
          yAxisIndex: 0,
          data: active,
          itemStyle: { color: '#22d3ee' },
          areaStyle: { color: 'rgba(34, 211, 238, 0.12)' },
        },
        {
          name: '累计越线',
          type: 'line',
          smooth: true,
          yAxisIndex: 1,
          data: totalFlow,
          itemStyle: { color: '#34d399' },
        },
      ],
    })
  }
}

function handleResize() {
  barChart?.resize()
  lineChart?.resize()
}

watch(() => [props.classCounts, props.trend], updateCharts, { deep: true })

onMounted(() => {
  initCharts()
  window.addEventListener('resize', handleResize)
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', handleResize)
  barChart?.dispose()
  lineChart?.dispose()
})
</script>

<style scoped>
.charts-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 14px;
}

@media (max-width: 1100px) {
  .charts-grid {
    grid-template-columns: 1fr;
  }
}

.chart-card {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.chart-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--text-main);
}

.chart-box {
  width: 100%;
  height: 220px;
}
</style>
