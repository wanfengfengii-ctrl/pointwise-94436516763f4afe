# 电影资料馆相邻小卷去响、审听与放映服务

资料馆把一条声带预制为可单独领取的相邻小卷。剪辑师在标出的接缝处做两拍去响并冻结修复稿；
审听员核听固定稿、按新旧版本对照转用旧听证；放映员按发行号领取单卷的已审 WAV 和接缝来源清单。
服务使用 Python 3.11 标准库，监听本机回环地址。

## 运行

```sh
python3.11 -B -m releases.service --db restoration.sqlite --port 8080
python3.11 -B check_project.py
python3.11 -B demo.py
```

新工作区默认 8000 Hz，可用 `--sample-rate` 选择首次建库的采样率，重开省略该参数沿用库内值，
采样率不一致会拒绝启动。临时块默认每块 1024 帧，可用 `--block-frames` 调整。启动只初始化表，
重复启动保留已提交记录。演示读取 `examples/restoration.json`，在独立临时工作区通过真实 HTTP 运行，
退出时清理临时目录。

## 去响规则

只在标出的接缝做两拍去响，且只重算后卷开头两拍；接缝前最近两拍的**原始 PCM** 作为参考，
前卷末端的两拍也计入。第 1 拍输出 `饱和(后卷首拍原值 - floor(接缝前两拍均值))`；
第 2 拍的参考窗滑入第 1 拍原值，即 `饱和(后卷第二拍原值 - floor(接缝前最后一拍, 后卷首拍原值))`，
均值向下取整，结果饱和到 `[-32768,32767]`。前卷 WAV 保留原值，因此后卷无需前卷文件即可正确播放，
两卷连续领取拼接等于整轨。

题面示例：接缝前 `[2,6]`、后 `[10,14]` 得到 `[6,6]`；前末替换为 `[4,4]` 时第 1 拍仍为 6
但接缝来源已改（旧听证不可转用），第 2 拍变为 7。

## 接口

所有请求和响应均为 JSON。素材、修订、试听和发行使用数值 ID，确认号是 `confirm-` 开头的字符串。
帧从 0 起计，一帧为一个样本，所有窗口左闭右开。

| 步骤 | 接口 | 请求及结果 |
| --- | --- | --- |
| 1. 登记原件 | `POST /assets` | `{"source":"前卷","sample_rate":8000,"samples":[2,6]}`，返回 `asset_id` 等。 |
| 2. 冻结小卷稿 | `POST /cuts` | `{"project_id":"film-1","reels":[{"reel_code":"F","asset_id":1,"start":0,"end":2}],"seams":[{"boundary":1}]}`。后继稿另传 `parent_revision_id`。返回 `revision_id`、有序 `reels` 和 `seams`。 |
| 3. 预览 | `GET /cuts/1/preview?start=0&end=4` | 返回 `revision_id`、`window`、去响后 `samples`。省略端点时分别用 0 和版末。 |
| 3b. 接缝来源 | `GET /cuts/1/seams` | 返回每个接缝的受影响窗、参考帧实例与受影响帧实例。 |
| 4. 打开试听 | `POST /auditions` | `{"revision_id":1}`，或带 `compare_revision_id` 做新旧版本对照。返回试听号、初始进度、转用 `heard`、`pending`、`padded_windows` 和 `invalidations`。 |
| 5. 推进与回听 | `POST /auditions/1/transport` | `{"op":"advance","frames":1}`、`{"op":"seek","position":0}` 或 `{"op":"pause"}`。返回 `position`、`paused`、`output_window`、`samples`、`heard`、`pending`、`padded_windows`。 |
| 6. 确认 | `POST /auditions/1/confirm` | 传空对象。整卷已听且无补位截面时返回 `confirmation_id`。 |
| 7. 单卷发放 | `POST /releases` | `{"revision_id":1,"reel_ordinal":1,"confirmation_id":"confirm-1"}`。同版确认且该卷已审后返回 `release_id`。重复发放同卷幂等。 |
| 8. 领取 | `GET /releases/1` | 返回身份、`cue_sheet`、本卷 `seam_sources` 和 `wav_base64`。重启后可用原号领取，换稿或重开不改已发行卷。 |

### 帧实例与版本对照

帧实例 ID 为 `卷代码#素材ID:源帧下标`，同一素材的重复引用因 `reel_code` 不同而保留不同实例。
打开对照试听时，旧版已听覆盖仅在**同原帧实例、同播放值、同接缝来源**且旧位置连续时转用；
插入同音的新帧、重排接缝或更换为等值但不同前件都会令相应范围回到待听，并在 `invalidations` 中
给出原因（`new-frame-instance`、`playback-value-changed`、`seam-source-changed`、
`range-no-longer-continuous`）和导致失效的接缝边界。

### 临时块、补零与发行

临时块只缓存当前试听取到的原始 PCM 块，无整卷渲染缓存；`reclaim()` 清空并返回回收块数。
缺少前卷边缘依据时，接缝两拍可补零试放，响应在 `padded_windows` 标出补位截面，该截面不计入已听、
不能据此签听；后补真实块后先消除补位截面的待听，再正常计入进度。预览和发行要求完整渲染，
缺块返回 503。每个发行卷的 `seam_sources` 只包含落在本卷开头的接缝，逐拍给出参考位置、参考帧实例、
向下取整均值、原始 PCM、输出 PCM 与是否饱和。

错误响应含 `error` 字段：非法输入 400，未知资源 404，跨项目父版/对照、欠听或确认不匹配 409，
缺块 503，发行提交失败 500（已有交付件仍可领取）。测试夹具通过
`server.cache.defer_once(revision_id, block_start, block_end)` 模拟一次取块不可用（一次性标记），
通过 `server.cache.reclaim()` 回收临时块。WAV 为固定采样率、单声道、有符号 16 位小端 PCM。
