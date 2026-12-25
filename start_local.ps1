# 一键启动本地前后端（PowerShell）
Write-Host "正在启动无人机多模态车流监测平台..." -ForegroundColor Cyan

Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$PSScriptRoot\backend'; python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$PSScriptRoot\frontend'; npm run dev"

Write-Host "后端 API 文档: http://127.0.0.1:8000/docs" -ForegroundColor Green
Write-Host "前端监测大屏: http://127.0.0.1:5173" -ForegroundColor Green
