# FrameFlow AI

面向普通用户的 Windows AI 视频画质增强软件（超分 + 插帧）。**阶段 1~5 已实现并可运行；阶段 6 提供打包脚本。**

- 目标平台：Windows 10 / 11 · Python 3.12 · NVIDIA CUDA GPU（以 4GB 显存为设计基线）
- 技术栈：PySide6 + FFmpeg/FFprobe + numpy + psutil/pynvml + PyInstaller（打包）+ PyTorch（真实 AI 引擎时接入）

## 已实现

### 阶段 1：软件骨架
- ✅ 主窗口 + 顶部导航（视频处理 / 模型管理 / 任务记录 / 设置 / 版本信息）
- ✅ 浅色 / 深色主题（浅色默认，即时切换并持久化）
- ✅ 设置持久化（`%APPDATA%\FrameFlowAI\settings.json`，原子写入，损坏自动回退）
- ✅ 任务记录持久化（`tasks.json`）+ 日志系统（滚动 + UTF-8）+ 全局异常兜底

### 阶段 2：视频管理
- ✅ 视频导入：文件选择 + 拖拽（MP4/MKV/MOV/AVI/WebM 等），FFprobe 真实解析
  （分辨率/帧率/时长/编码/音轨/大小）
- ✅ 缩略图（后台线程抽帧，失败如实提示不阻塞）
- ✅ 预览播放器：播放/暂停、时间轴拖动、音量/静音、全屏（QMediaPlayer，Windows FFmpeg 后端）
- ✅ 输出路径管理：`<源文件名>_<模板>.<格式>` 构建 + 全部输出选项持久化

### 阶段 3：视频处理基础设施
- ✅ 流式解码（ffmpeg rawvideo 管道，逐帧读取，内存峰值与时长无关 → 支持长视频）
- ✅ 流式编码（x264/x265 CRF）+ **音频流复制合并**（不兼容编码自动转 AAC）
- ✅ 直通引擎（`passthrough`：明确标注“无 AI 处理”，用于管线自检）
- ✅ 任务管理器：QThread 流水线 / 批次边界真暂停 / 安全取消 / 实时进度与速度 ETA
- ✅ 输出完整性校验（FFprobe 时长/帧数核对）+ `.part` 半成品清理 + 磁盘空间预算
- ✅ 任务面板真实联动 + 任务历史落盘

### 阶段 4：资源监控
- ✅ GPU（NVML：占用率/显存/温度/功耗）、CPU、内存 1 秒采样 → 状态栏实时显示
- ✅ GPU 不可用时如实降级显示原因（绝不伪造数据）
- ✅ 显存预算制（空闲 × 0.8 安全系数）+ CUDA OOM 标记识别（阶段 5 引擎接入后生效）

### 阶段 5：AI 模型框架
- ✅ 引擎基类（load/unload/process_batch/get_required_vram/validate_environment）
- ✅ 引擎注册表（模型页的“引擎可用性”即查此表，随注册自动解锁）
- ✅ 模型管理器：注册表扫描 + **SHA256 深度校验**（与哈希基准逐文件比对）
- ✅ 显存预算门禁（任务启动前校验，不足显式拒绝）

### 阶段 6：打包
- ✅ `tools/build_exe.py`：PyInstaller onedir 打包（配置/注册表/主题随包 + FFmpeg 随包复制）
- ✅ `--smoke` 冒烟模式（EXE 启动 2.5 秒自检退出）

## 真实 AI 引擎（阶段 5 已接入，GPU 实测）

| 引擎 | 状态 | 实测（RTX 3050 4GB） |
|---|---|---|
| Real-ESRGAN x4plus（RRDBNet，fp16 + tile） | ✅ 已接入 | 320x240→1280x960 全程 65.7s（约 0.9 帧/秒输出） |
| realesr-animevideov3（SRVGG，x2/x3/x4） | ✅ 已接入 | 权重加载验证通过 |
| general-x4v3（含降噪权重插值） | ✅ 已接入 | 降噪强度 0~100% 联动 |
| 4x-UltraSharp（ESRGAN 键名重映射） | ✅ 已接入 | 老键名自动转换 |
| RIFE v4.26（timestep 任意倍率） | ✅ 已接入 | ×2 插帧 108 帧/秒输出 |
| 超分→插帧链（两遍扫描，中间近无损） | ✅ 已接入 | 端到端通过 |

权重键名均与官方发布文件逐一验证（x4plus 702 键、RIFE 158 键等）。
AI 层依赖（torch cu121 约 2.4GB）见 requirements-ai.txt；未安装时引擎如实不可用。

## 尚未实现（如实标注）

| 项 | 状态 |
|---|---|
| 模型下载器（多源+断点续传）/ TensorRT 本机编译 | 下载通道已验证（见 D:\Video Models\MANIFEST.md） |
| 增强强度 / 锐化强度滑块 | 预留参数（当前引擎不含，界面如实标注） |

## 运行

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

- FFmpeg：将 `ffmpeg.exe` / `ffprobe.exe` 放入 `bin\ffmpeg\`（随包分发位置），
  或加入 PATH，或在设置页指定；缺失时界面红色如实提示。
- 模型目录：默认 `%LOCALAPPDATA%\FrameFlowAI\models`，可在“设置/模型管理页”改为 `D:\Video Models`。

## 测试

```bash
.venv\Scripts\python -m unittest tests.test_settings tests.smoke_app -v   # 不依赖 FFmpeg
.venv\Scripts\python -m unittest tests.test_video_info tests.test_pipeline -v  # 依赖 FFmpeg（自动生成样例）
```

## 打包（阶段 6）

```bash
.venv\Scripts\python tools\build_exe.py     # 产物 dist/FrameFlowAI/
dist\FrameFlowAI\FrameFlowAI.exe --smoke    # 冒烟自检
```

## 目录结构

```
FrameFlowAI/
├── main.py                  # 入口（--smoke 冒烟模式）
├── tools/build_exe.py       # 阶段 6 打包脚本
├── config/                  # defaults.json（只读默认）+ settings.py（持久化服务）
├── gui/                     # main_window / app_context / pages / components / dialogs / styles
├── core/                    # context / exceptions / video_info / video_reader / video_writer
│                            #   task_manager / task_queue / resource_manager
├── engines/                 # base_engine / passthrough_engine / registry（AI 引擎在此注册）
├── models/                  # model_registry.json + model_manager.py（扫描/SHA256 校验）
├── monitoring/              # gpu / cpu / memory 监控 + monitor_service
├── utils/                   # logger / error_handler / ffmpeg_utils / file_utils
├── tests/                   # 设置/冒烟/视频解析/端到端流水线
├── bin/ffmpeg/              # ffmpeg.exe / ffprobe.exe（查找顺序：设置 → PATH → 此目录）
├── logs/  output/  assets/
```

## 设计约定

1. GUI 与处理引擎完全解耦：页面只经 `AppContext` 取服务，帧数据永不跨线程传递给 UI。
2. 所有耗时操作在后台线程；未实现的功能界面明确标注，不显示假数据（规范 11/12）。
3. 不硬编码绝对路径；用户配置写 `%APPDATA%`，运行数据写 `%LOCALAPPDATA%`
   （可用 `FRAMEFLOW_CONFIG_DIR` / `FRAMEFLOW_DATA_DIR` 环境变量覆盖；打包后根目录=EXE 所在目录）。
4. 4GB 显存优先：显存预算制、保守批次（4 帧）、OOM 降批重试上限 2 次、失败只终止任务不崩溃。
5. 暂停为批次边界真暂停（上游解码进程因管道缓冲自然阻塞）；取消清理全部半成品与临时文件。
