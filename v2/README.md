# StreamGlow / 流光 v2

`v2` 是原 ESP32-C3 AI 状态灯的独立新版本。`master` 仅作为参考，v2 不考虑历史兼容性，也不兼容旧版纯文本命令。

本版本目标：

- 使用通用状态协议，不绑定 Claude Code
- 支持 Claude Code、Codex 等 AI 工具适配器
- 支持 Wi-Fi TCP 与 ESP32-C3 原生 BLE 两种设备传输
- Python 环境使用 `uv` 管理
- 推荐使用本地 daemon，daemon 会在 BLE 模式下串行发送并尽量复用 BLE 设备扫描结果/连接，降低高频 Hook 的扫描和连接开销

---

## 目录结构

```text
v2/
├── protocol.md
├── README.md
├── Simulator/
│   └── index.html
├── ESP32/
│   ├── tcp_version/
│   │   └── ai_status_led_tcp.ino
│   └── ble_version/
│       └── ai_status_led_ble.ino
└── Python/
    ├── bridge.py
    ├── config.example.json
    ├── pyproject.toml
    ├── requirements.txt
    ├── adapters/
    │   ├── claude.py
    │   └── codex.py
    └── transport/
        ├── tcp.py
        ├── ble.py
        └── simulator.py
```

---

## 流光模拟器（无需硬件）

如果只是想预览 LED 灯效，可以直接打开纯前端模拟器：

```bash
open v2/Simulator/index.html
```

模拟器支持：

- 点击状态按钮切换 `session_start`、`thinking`、`generating`、`busy`、`success`、`error`、`alarm`、`off`
- 输入通用状态协议 JSON，例如 `{"state":"alarm","source":"simulator"}`
- 预览红、黄、绿三颗 LED 的默认灯效

模拟器也可以接入 daemon 查看真实 Hook 效果：

```bash
cd v2/Python
uv run bridge.py serve --transport simulator --local-host 127.0.0.1 --local-port 47810 --simulator-host 127.0.0.1 --simulator-port 47801
```

然后打开页面：

```bash
open ../Simulator/index.html
```

点击页面里的 `Connect`，连接默认事件地址：

```text
http://127.0.0.1:47801/events
```

之后 Claude / Codex Hook 写入 `127.0.0.1:47810` 的真实状态，会实时显示在模拟器页面中。

如果 `47800` 未被 PromLight 或其他服务占用，也可以把 `--local-port 47810` 改回 `--local-port 47800`。

---

## 通用状态协议

v2 只接受 JSON 行协议：

```json
{"state":"thinking","source":"claude","session":"proj-a","message":"Analyzing code"}
```

字段：

| 字段 | 必填 | 说明 |
|------|------|------|
| `state` | 是 | 标准状态 |
| `source` | 否 | 来源 AI 工具，如 `claude`、`codex` |
| `session` | 否 | 会话 ID，预留给后续多设备路由 |
| `message` | 否 | 日志文本 |

---

## 标准状态与默认灯效

灯效按 PromLight quickstart 默认灯效对齐：

| 状态 | 含义 | LED 效果 |
|------|------|----------|
| `session_start` | 新对话开始 | 红、黄、绿三颗灯闪烁一下，然后绿灯常亮 |
| `thinking` | 正在处理：思考、修改文件、执行命令 | 黄灯常亮 |
| `generating` | AI 正在生成输出，归入正在处理 | 黄灯常亮 |
| `busy` | 工具执行中，归入正在处理 | 黄灯常亮 |
| `success` | 处理完成，当前空闲 | 绿灯常亮 |
| `error` | 本轮出现错误 | 红灯闪烁 |
| `alarm` | 正在等待确认或回复 | 黄灯闪烁 |
| `off` | 对话结束 | 绿灯长周期呼吸 |

---

## 推荐架构

```text
Claude / Codex / Cursor / 其他 AI 工具
        ↓ Hook
uv run bridge.py hook
        ↓ localhost JSON
uv run bridge.py serve
        ↓ BLE 或 TCP
ESP32-C3
        ↓
三色 LED
```

---

## ESP32-C3 BLE 固件

文件：`v2/ESP32/ble_version/ai_status_led_ble.ino`

BLE 参数：

- 设备名：`STREAMGLOW`
- Service UUID：`0000FFE0-0000-1000-8000-00805F9B34FB`
- Characteristic UUID：`0000FFE1-0000-1000-8000-00805F9B34FB`
- 广播策略：默认持续广播，方便 daemon 随时发现设备
- 写入内容：通用状态协议 JSON 行，例如 `{"state":"thinking","source":"claude"}`

Arduino 依赖：

- ESP32 Arduino Core
- `NimBLE-Arduino`

---

## ESP32-C3 TCP 固件

文件：`v2/ESP32/tcp_version/ai_status_led_tcp.ino`

默认端口：`47800`

只支持一种输入：

```json
{"state":"thinking","source":"claude","message":"Analyzing code"}
```

使用前需要修改固件里的 Wi-Fi：

```cpp
const char *WIFI_SSID = "YOUR_WIFI_SSID";
const char *WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";
```

---

## Python 环境（uv）

```bash
cd v2/Python
uv sync
```

项目 Python 版本由 `uv` 管理，要求 `Python >= 3.11`。如果本机系统 Python 较旧，不需要降级代码兼容，直接让 `uv` 安装/使用新版本 Python 即可。

---

## 手动测试

### TCP 直连设备

```bash
uv run bridge.py send --transport tcp --host 192.168.1.100 --port 47800 --state thinking --source manual
```

### BLE 直连设备

```bash
uv run bridge.py send --transport ble --ble-device STREAMGLOW --state thinking --source manual
```

---

## 启动本地 daemon

### BLE daemon

```bash
uv run bridge.py serve --transport ble --ble-device STREAMGLOW --local-host 127.0.0.1 --local-port 47800
```

### TCP daemon

```bash
uv run bridge.py serve --transport tcp --host 192.168.1.100 --port 47800 --local-host 127.0.0.1 --local-port 47800
```

### Simulator daemon（无需硬件，查看真实 Hook 效果）

`send --transport simulator` 会临时创建私有事件服务，浏览器无法接收到，因此已禁用。模拟器应使用 daemon 路径：

```bash
uv run bridge.py serve --transport simulator --local-host 127.0.0.1 --local-port 47810 --simulator-host 127.0.0.1 --simulator-port 47801
```

启动后打开模拟器页面，并点击 `Connect`：

```bash
open ../Simulator/index.html
```

模拟器会通过 SSE 连接：

```text
http://127.0.0.1:47801/events
```

本地协议测试：

```bash
printf '{"state":"thinking","source":"manual","message":"hello"}\n' | nc 127.0.0.1 47810
```

显式状态 Hook 测试：

```bash
uv run bridge.py hook --adapter codex --local-host 127.0.0.1 --local-port 47810 --state busy --source codex --message manual-test
```

---

## Claude Code Hook 示例

推荐让 Hook 写入本地 daemon：

```json
{
  "hooks": {
    "UserPromptSubmit": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "cd /path/to/v2/Python && uv run bridge.py hook --adapter claude",
            "timeout": 2
          }
        ]
      }
    ],
    "PreToolUse": [
      {
        "matcher": "*",
        "hooks": [
          {
            "type": "command",
            "command": "cd /path/to/v2/Python && uv run bridge.py hook --adapter claude",
            "timeout": 2
          }
        ]
      }
    ],
    "PostToolUse": [
      {
        "matcher": "*",
        "hooks": [
          {
            "type": "command",
            "command": "cd /path/to/v2/Python && uv run bridge.py hook --adapter claude",
            "timeout": 2
          }
        ]
      }
    ],
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "cd /path/to/v2/Python && uv run bridge.py hook --adapter claude",
            "timeout": 2
          }
        ]
      }
    ]
  }
}
```

---

## Codex 适配

Codex 侧如果能把事件 JSON 通过 stdin 传给命令，可以使用：

```bash
uv run bridge.py hook --adapter codex
```

如果 Codex Hook 不传 stdin，建议在配置里按事件显式传 `--state`，例如：

```bash
uv run bridge.py hook --adapter codex --local-host 127.0.0.1 --local-port 47810 --state busy --source codex --message PreToolUse
```

或直接向本地 daemon 发送通用状态协议：

```bash
printf '{"state":"busy","source":"codex","message":"running command"}\n' | nc 127.0.0.1 47810
```

---

## 配置文件

复制配置：

```bash
cp config.example.json config.json
```

`config.json` 中的 `daemon.host` / `daemon.port` 会同时影响：

- `serve --config config.json` 的监听地址
- `hook --config config.json` 向本地 daemon 发送状态的地址

命令行显式传入的 `--local-host` / `--local-port` 优先级最高。

使用配置：

```bash
uv run bridge.py serve --config config.json
uv run bridge.py hook --config config.json --adapter claude --state busy
```

---

## 说明

- `ESP8266` 本身不支持蓝牙，本版本主实现使用 `ESP32-C3` 原生 BLE。
- v2 不实现 PromLight 的 `cmd` DSL，当前阶段只实现通用状态协议。
- v2 不兼容旧版纯文本状态命令。
