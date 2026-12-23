# 毕设仓库 Git 日常管理、修改与回退指南

这份速查手册专门针对毕设开发场景（本地写代码 + 云服务器拉代码训练），日常 95% 的操作都在下面。

---

## 一、日常开发标准流程（修改 → 提交 → 推送）

每次完成一个小功能或一轮实验修改后，执行以下 4 步：

```powershell
# 1. 查看当前哪些文件被修改、新增或删除
git status

# 2. 查看具体改了哪几行代码（提交前养成好习惯）
git diff

# 3. 把修改加入暂存区（. 表示全部；也可以只加单个文件 git add path/to/file）
git add .

# 4. 提交到本地仓库，写清楚本次改了什么
git commit -m "feat: 实现跨模态门控融合模块"

# 5. 推送到 GitHub 远程仓库
git push origin main
```

> **推荐的 commit 信息前缀**：
> - `feat:` 新增功能（如 `feat: 接入 ByteTrack 跟踪器`）
> - `fix:` 修复 Bug（如 `fix: 修复多卡训练设备硬编码问题`）
> - `exp:` 算法实验/调参（如 `exp: 调整 NWD 损失权重至 0.5`）
> - `docs:` 更新文档/README
> - `refactor:` 重构代码（不改变功能）

---

## 二、云端服务器同步代码（本地写，云端跑）

在云端 GPU 服务器上：

```bash
# 首次拉取仓库
git clone https://github.com/Dailers1/Graduation-Project.git
cd Graduation-Project

# 之后每次本地 push 完，云端只需拉取最新代码
git pull origin main
```

---

## 三、分支管理（做大改动/新实验时强烈推荐！）

想尝试一个不确定效果的模型改进（比如换融合模块、改 Loss），**不要直接在 `main` 上硬改**，新建一个分支试错，效果好再合并，不好直接删分支：

```powershell
# 1. 新建并切换到实验分支
git checkout -b exp/p2-head

# 2. 在该分支正常修改、git add、git commit ...

# 3. 效果好：切回 main 并合并
git checkout main
git merge exp/p2-head
git push origin main

# 4. 效果不好：切回 main，直接删除实验分支（main 毫发无损）
git checkout main
git branch -D exp/p2-head
```

---

## 四、各种“后悔药”（撤销修改 & 版本回退）

先看历史提交记录，找到你要回退的目标版本号（前 7 位哈希，如 `a1b2c3d`）：

```powershell
git log --oneline -n 15
```

根据你处于哪个阶段，对应不同的回退方式：

### 场景 1：改乱了文件，但**还没 `git add`**（想丢弃本地修改）
```powershell
# 撤销单个文件的修改
git checkout -- 文件路径

# 撤销所有已跟踪文件的修改（谨慎！未提交的改动会彻底消失）
git checkout -- .
```

### 场景 2：已经 `git add` 了，但**还没 `git commit`**（撤出暂存区）
```powershell
# 取消暂存，但保留你写的代码改动
git reset HEAD 文件路径
# 或者全部取消暂存
git reset HEAD
```

### 场景 3：已经 `git commit` 了，但**还没 `git push`**
- **只想改一下上次的提交说明或漏加了一个文件**：
  ```powershell
  git add 漏掉的文件
  git commit --amend -m "新的提交说明"
  ```
- **想撤销最近一次 commit，但保留代码改动**（最安全）：
  ```powershell
  git reset --soft HEAD~1
  ```
- **想彻底回到某个历史版本，丢弃之后所有修改**（⚠️ 慎用）：
  ```powershell
  git reset --hard 目标版本号
  ```

### 场景 4：已经 `git push` 到 GitHub 了，想回退某个提交（最推荐的安全做法）
```powershell
# 生成一个“反向提交”来抵消目标提交，不破坏历史记录，云端服务器 git pull 不会冲突
git revert 目标版本号
git push origin main
```

### 终极救命稻草：`git reflog`
即使你不小心 `git reset --hard` 回退错了，Git 也会在本地保留操作日志：
```powershell
git reflog                 # 找到误删前的版本号
git reset --hard 那个版本号  # 一键找回
```

---

## 五、毕设避坑提醒（大文件千万别提交！）

- 数据集图片/视频（`.mp4`、`.jpg`）、模型权重（`.pt`、`.onnx`）、`node_modules/` 都已写入 `.gitignore`，**不要强行 `git add -f`**，否则 GitHub 会拒绝推送（单文件 > 100MB 会报错）。
- 如果不小心把大文件提交了还没 push，立即用 `git reset --soft HEAD~1`，删掉大文件或加入 `.gitignore` 后再重新提交。
