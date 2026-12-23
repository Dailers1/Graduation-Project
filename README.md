# 基于多模态融合的无人机微小车辆流监测系统设计与实现

本仓库为毕业设计项目仓库，包含**多模态微小目标检测算法工程**（云端 GPU 训练）与**无人机微小车辆流监测 Web 平台**（本地 CPU/轻显卡流畅运行）。

## 项目结构

```text
Graduation-Project/
├── algorithm/          # 云端训练：双分支 YOLO11 改进模型、融合模块、NWD Loss、数据转换与 ONNX 导出
├── backend/            # 后端服务：FastAPI + ONNX Runtime + ByteTrack(+GMC) + 车流计数/拥堵分析 + SQLite
├── frontend/           # 前端大屏：Vue 3 + Vite + Element Plus + ECharts + 交互式计数线/ROI 绘制
├── datasets/           # 本地小型测试样例（大数据集不入库）
└── docs/               # 实施规划、Git 管理指南、论文实验记录模板
```

## 核心文档

- [实施规划 (implementation_plan.md)](docs/implementation_plan.md)
- [Git 日常管理、修改与回退指南 (git_guide.md)](docs/git_guide.md)

## 快速开始（后续完善）

1. **后端**：进入 `backend/`，安装依赖后启动 FastAPI 服务。
2. **前端**：进入 `frontend/`，安装依赖后运行 `npm run dev`。
3. **算法**：同步 `algorithm/` 至 GPU 服务器进行 DroneVehicle / RGBT-Tiny 训练并导出 ONNX 权重。
