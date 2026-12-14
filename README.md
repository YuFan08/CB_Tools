# CB_Tools

基于 Python 3.13+ 极致精简、高效的异步直播流监控与下载工具，使用顶级企业级开发规范打造。

## 架构升级说明 (2026 重构版)

1. **API 驱动提取**: 彻底弃用脆弱的 HTML 页面爬取方式，改用 Chaturbate 官方前端 AJAX 接口 (`/get_edge_hls_url_ajax/`)。响应更快、更稳定，原生支持 `bandwidth` 选择。
2. **架构焕新 (`extractor.py`)**: 引入专门的提取器层，将 API 响应解析、CMAF Edge 特殊处理逻辑封装，代码更具表现力。
3. **依赖精简**: 移除 `selectolax` 等 HTML 解析库，回归轻量化，减少二进制依赖冲突。
4. **性能极致化**:
   - `httpx` (HTTP/2) + 异步并发：毫秒级完成数十个主播的状态检查。
   - 智能重试：基于 `Tenacity` 的指数退避机制，完美应对网络波动。
5. **防御性编程**: 深度结合 Pydantic V2，对流地址进行严格的 URL 格式校验与业务逻辑拦截。
6. **可观测性**: `Loguru` 接管全链路日志，支持异步非阻塞写入，确保高并发下的 IO 性能。
7. **自动化运维**: 内置磁盘空间熔断机制，配合 FFmpeg 优雅终止逻辑，确保录制文件的完整性。

## 目录结构

```text
CB_Tools/
├── pyproject.toml       # 核心配置文件 (依赖、工具链、业务参数)
├── uv.lock              # 依赖锁定
├── README.md
├── src/
    └── cb_tools/
        ├── __main__.py          # 异步启动入口
        ├── config.py            # Pydantic 配置解析中心
        ├── core/
        │   ├── exceptions.py    # 领域模型异常定义
        │   ├── logger.py        # 结构化日志配置
        │   └── models.py        # 业务状态模型
        ├── network/
        │   ├── client.py        # 高性能 HTTP/2 异步客户端
        │   ├── hls.py           # LL-HLS 播放列表与音视频分片的本机转发
        │   └── extractor.py     # AJAX API 解析与流地址提取
        ├── services/
        │   ├── orchestrator.py  # 核心监控调度总线
        │   ├── downloader.py    # FFmpeg 进程生命周期管理
        │   └── ui.py            # Rich 终端 UI 反馈
        └── utils/
            └── system.py        # 系统级工具 (磁盘、FFmpeg 校验)
```

## 配置说明 (pyproject.toml)

项目业务逻辑配置已统一收拢至 `pyproject.toml`：

```toml
[tool.cb_tools]
download_directory = "./downloads"
models = ["name1", "name2"]
min_sleep_seconds = 600
max_sleep_seconds = 900
disk_usage_threshold = 95
```

## 快速开发与运行

需要系统 PATH 中可运行的 `ffmpeg`。在项目根目录运行以下命令。

```bash
# 同步环境
uv sync

# 启动程序
uv run cb-tools
```

按 `q` 停止录制并等待 MP4 写入完成。日志保存在 `logs/` 中，下载失败时会显示 FFmpeg 退出码和错误摘要。

对于 `*.live.mmcdn.com` 的 LL-HLS 公开直播，程序使用 `curl-cffi` 读取最高码率的视频及对应音轨。每次录制会在 `127.0.0.1` 开启临时端口，供 FFmpeg 读取播放列表和分片，录制结束后自动关闭。其他流地址仍由 FFmpeg 直接读取。

运行离线回归测试可使用 `uv run python -m unittest discover -v`。
