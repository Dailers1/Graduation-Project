# 基于多模态融合的无人机微小车辆流监测系统设计与实现

本仓库为毕业设计项目仓库，采用**算法与展示彻底解耦**架构：云端 GPU 服务器负责多模态微小目标检测模型训练并提供推理 API（或导出 ONNX），本地运行 **FastAPI + ByteTrack(+GMC) + Vue 3 + ECharts** 车流监测大屏平台。

## 项目结构

```text
Graduation-Project/
├── backend/                # 后端服务：FastAPI + ByteTrack(+GMC) + 越线/ROI统计 + SQLite + Remote API/ONNX/Mock
├── frontend/               # 前端大屏：Vue 3 + Vite + ECharts + 交互式计数线/ROI 绘制
├── docs/                   # 实施规划、Git 管理指南
├── start_local.ps1         # Windows 一键启动前后端脚本
└── README.md
```

## 快速启动本地平台

### 1. 启动后端（端口 8000）
```powershell
cd backend
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```
接口文档：`http://127.0.0.1:8000/docs`

### 2. 启动前端大屏（端口 5173）
```powershell
cd frontend
npm install
npm run dev
```
浏览器打开：`http://127.0.0.1:5173`

> Windows 也可以直接右键运行根目录下的 `start_local.ps1` 一键拉起前后端。

## 运行自动化测试

```powershell
python -m pytest backend/tests -v
cd frontend; npm run build
```

## 接入云服务器多模态模型 API

模型在 GPU 服务器训练完成后，只需提供一个 `POST /infer` 接口并在前端「视频上传与 API 接入」页面填写地址即可无缝接入：

- **请求 JSON**：`{"rgb_b64": "<JPEG Base64>", "ir_b64": "<JPEG Base64 或 null>", "conf_thresh": 0.25}`
- **返回 JSON**：`{"detections": [{"bbox": [x1, y1, x2, y2], "score": 0.91, "class_id": 0, "class_name": "car"}]}`

## 核心文档

- [实施规划 (implementation_plan.md)](docs/implementation_plan.md)
- [Git 日常管理、修改与回退指南 (git_guide.md)](docs/git_guide.md)
