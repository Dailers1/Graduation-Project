# 基于多模态融合的无人机微小车辆流监测系统设计与实现 — 实施规划

## 目标概述

本毕业设计以已有国家级大创项目（无人机多模态微小目标检测）为基础，分**算法改进**与**系统落地**两大主线推进，形成从“双模态训练 → 轻量化导出 → 多目标跟踪计数 → Web 可视化监测平台”的完整工程闭环：

1. **算法侧（云服务器训练）**：从零构建结构清晰、支持多卡 DDP 且无设备冲突的双分支（RGB + IR）YOLO11 改进架构；针对无人机微小目标和昼夜模态退化问题，引入微目标检测层、跨模态自适应门控融合模块与小目标友好回归损失；在 **DroneVehicle** 上完成检测消融实验，在 **RGBT-Tiny** 上完成连续视频车流跟踪评测，并支持导出 **ONNX** 轻量化权重。
2. **平台侧（本地 CPU/轻显卡流畅运行）**：基于 **FastAPI + Vue 3 + ECharts** 搭建前后端分离的无人机微小车流监测大屏系统；后端集成 **ONNX Runtime + ByteTrack（可选 GMC 相机运动补偿）** 与虚拟越线/区域统计引擎，实现双模态同屏可视化、分车型双向计数、车流密度/趋势监控、拥堵告警及历史报表导出。

## 关键架构决策

- **多卡/共享服务器 DDP 安全规范**：所有自定义模块严格使用输入张量的 `x.device` 与 `x.dtype`（零硬编码 `.cuda()` / `cuda:0`），训练脚本显式支持 `CUDA_VISIBLE_DEVICES` 隔离，并提供前向/反向设备一致性单元测试。
- **统一水平框（HBB）标注格式**：DroneVehicle（裁剪白边 + OBB 转 HBB）与 RGBT-Tiny 统一为 YOLO HBB 5 类格式（`car, truck, bus, van, freight_car`），无缝对接 ByteTrack 与越线计数。
- **本地轻量化推理**：后端支持 `onnx`（CPU / DirectML 流畅演示）、`pytorch` 与 `mock`（无权重阶段联调测试）三种模式。

## 分阶段计划

1. **阶段一：仓库初始化与双模态数据规范**（`algorithm/data/`、`docs/`）
2. **阶段二：改进双分支 YOLO11 模型工程**（`algorithm/models/`、`algorithm/scripts/`）
   - 跨模态自适应门控融合模块（CMGF）
   - P2 微小目标检测层
   - NWD + CIoU 混合回归损失
   - ONNX 导出与 RGBT-Tiny MOT 评测
3. **阶段三：车流跟踪与分析引擎**（`backend/core/`）
   - 统一检测器抽象 + ByteTrack（+ 可选 GMC 全局运动补偿）
   - 双向虚拟计数线 + ROI 密度与拥堵告警
4. **阶段四：前后端分离车流监测平台**（`backend/` + `frontend/`）
   - FastAPI REST + WebSocket 实时双模态流 + SQLite 历史库与 CSV 导出
   - Vue 3 + ECharts 监测大屏（支持手绘计数线与 ROI 区域）
