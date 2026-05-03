# AUTOPILOT_PROGRESS.md

## 最新自动推进（前端侧）

### 已完成

- 已启用“强联调模式”开关：
  - `VITE_STRICT_BACKEND_CONTRACT`
- REST/WS 合约校验已接入：
  - `src/services/api.ts`
  - `src/services/wsRealtime.ts`
  - `src/services/wsKnowledge.ts`
- 关键契约文档已固化：
  - `CONTRACT_LOCK.md`
  - `FRONTEND_PM_SYNC.md`

### 本轮补充

- Realtime 页改为默认 `Session Idle`，用户主动点击 `Start Recording` 才开始采集与推流。
- 状态条新增 idle/active 视觉状态（灰点/红点）。
- Realtime WS 绑定真实 `session_id`，并增加 `connecting/connected/error/closed` 状态回显。
- MAIDX 页已接入 `extract/upload` 真实文件上传路径（可选本地文件直传）。
- MAIDX 结果新增 `docling_blocks` 展示列表，并支持 `date` 字段类型。
- Realtime/Knowledge 两个 WS 已接入 `ping/pong` 心跳延迟显示与超时告警。
- API 旧过渡函数已收敛（移除无用 parse job 缓存链路），MAIDX 改为单一路径调用。
- 契约模式默认改为严格（`VITE_STRICT_BACKEND_CONTRACT` 未配置时按 `true` 处理，可显式设为 `false` 关闭）。
- REST 非 2xx 响应优先解析后端 RORO `error.code/error.message` 并上抛，减少 `API_ERROR_<status>` 黑盒报错。
- Realtime session 对 `rtc_config` / `rtcConfig` 做统一映射，兼容后端 snake_case 输出。
- 修复 `uploadDatabaseFile()` fallback 分支中 `FormData` 未定义问题，避免直传回退路径运行时错误。
- Knowledge Tab 增加 `graph_version` 门禁，忽略过期增量事件，降低重复 upsert 风险。
- `ForceGraph3D.vue` 增加 ResizeObserver 自适应与组件卸载资源释放，改善长会话稳定性。
- Realtime 采集分片改为显式音频语义字段：`audioBase64 + mimeType + sampleRate + channels`，并透传到 WS `audio_chunk`。
- 后端 `AudioChunkPayload` 增加空字符串约束（`session_id/chunk_id/audio_base64/mime_type` 最小长度校验）。
- 新增后端回归用例：空 `audio_base64` 将返回 `VALIDATION_ERROR`。
- MAIDX 侧将后端 `docling_blocks(block_id/page_number)` 统一映射为前端 `doclingBlocks(id/page)`。
- `PdfSideBySide.vue` 增加 Docling Blocks 可视区，形成 PDF 片段 + 结构化表 + Docling 证据层联动展示。
- Realtime「听记联动」：`AnchorOffset` 将麦克风时间轴写入 editor storage；`WebRtcCapture` 累积录音 Blob，停止后可 `<audio>` 回放；笔记条目点击跳转对应时间与字幕高亮；**点击笔记时在字幕列表内 `scrollIntoView` 对齐最近时间轴字幕行（无回放也可滚动）**；锚点上送增加防抖。
- `wsRealtime.ts` 收敛为稳定的直连 `audio_chunk` 发送（移除半成品队列/backpressure 片段，修复构建）。
- Knowledge 3D 图：`ForceGraph3D` 对 `graphData` 更新做 48ms 防抖，并按 `id` / `source+target` 去重，减轻 WS 高频增量时的卡顿。

- MAIDX 上传页增加 **Extraction jobs** 面板：调用 `GET /api/maidx/jobs`，`running` 时每 2.5s 轮询；抽取完成后自动刷新列表（对齐 PM「提取生命周期可见性」与测试手册 §6.2）。
- `api.ts` 增加 `getApiBaseUrl()` / `getRealtimeWsUrl()` / `getKnowledgeWsUrl()`：设置里的 **API Base URL** 覆盖 `VITE_API_BASE_URL`，并在 env 为路径形式时与当前 host 组合出 WSS（对齐 §6.4 配置生效）。
- 设置弹窗增加 **API Base URL** 字段与说明文案。

- MAIDX **Extraction jobs** 行可选中：再次点击收起；详情区调用 **`getMaidxExtractJob`**（`GET /api/maidx/jobs/{id}`）展示 `result` / `error` / `telemetry`，列表轮询时自动静默刷新当前展开任务（对齐 PM §7 与测试手册 §6.2 单任务追踪）。
- **`POST /api/maidx/extract/upload`**（`requestBackendMultipart`）随请求附带 **`X-Embedding-*`** 与 API 设置中的 DeepInfra/LLM 头，与 **`runExtract`** 策略一致；`extractMaidxUpload` 支持可选 **`embedModel`** 覆盖默认嵌入模型。
- **`MaidxExtractJob`** 类型补充可选 **`result` / `telemetry`** 字段（与运行时任务字典对齐）。

### 本轮验证

- 前端构建验证通过：`npm run build`。
- 后端路由测试通过：`pytest tests/test_api_routes.py -q`（30 passed）。
- 前端再次构建验证通过：`npm run build`（含实时链路与 MAIDX 可视增强）。

### 待产品经理确认

1. 是否将 strict 模式在 staging 环境默认开启？
2. `api/realtime/session` 是否保留，或直接由前端固定使用 `/ws/realtime/audio`。
3. MAIDX 结果中 `docling_blocks` 的最终渲染优先级（先文本块还是先表格）。
