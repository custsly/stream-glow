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

单行 JSON 帧最大为 `512` 个 UTF-8 字节（包含行尾换行）。Hook 侧应保持 `message` 简短，超出限制会被 daemon 或固件拒绝。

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
- `NimBLE-Arduino` 2.x
- `ArduinoJson`

---

## 玩具红绿灯硬件改造接线

本节记录当前玩具红绿灯改造方案：原玩具电池仓为两节 AA 干电池供电，改为 `14500` 标称 `3.7V` 锂电池 + 锂电池充放电/升压小板供电，ESP32-C3 通过三个 GPIO 分别驱动红、黄、绿三路 LED。

### 已确认前提

- 电池使用 `14500 Li-ion` 锂电池，标称 `3.7V`，满电约 `4.2V`，不是普通 `1.5V AA` 一次性锂电池。
- 充放电小板支持 `3.7V` 锂电池充电，并提供 `5V` 输出。
- ESP32-C3 开发板接 `5V` / `VIN` 输入端，不把 `5V` 直接接到 `3V3` 引脚。
- 玩具 LED 为共 GND 设计，三个 LED 阳极分别接 ESP32 GPIO，公共阴极接 GND。
- 三路 LED 每路单独串联 `470Ω` 限流电阻。
- 原玩具开关用于切断充放电小板 `5V OUT+` 到 ESP32 `5V/VIN` 的供电。
- 如果需要长期插电使用，充放电/升压小板必须明确支持边充边用、电源路径管理或负载优先，并具备过充、过放、过流、短路保护；未确认模块规格前，只按短时测试处理。
- 焊点测试通过后使用绝缘胶带或 UV 胶覆盖，避免电池仓内短路。

### 电源接线

```text
14500 电池正极  →  充放电小板 B+
14500 电池负极  →  充放电小板 B-

充放电小板 OUT+ / 5V+  →  玩具原开关一端
玩具原开关另一端       →  ESP32 5V / VIN

充放电小板 OUT- / GND  →  ESP32 GND
ESP32 GND              →  LED 共 GND
```

等价结构：

```text
14500
  │
  ├── B+ / B- 充放电小板
  │
  ├── OUT+ ── 原玩具开关 ── ESP32 5V / VIN
  │
  └── OUT- ─────────────── ESP32 GND ─── LED 共 GND
```

注意：如果 ESP32 板子的电源脚只标 `3V3` / `3.3V`，不要接 `5V`；只有确认是 `5V` / `VIN` 输入端时才按本方案接线。

### LED 接线

当前固件默认引脚：

```cpp
const uint8_t PIN_RED = 5;
const uint8_t PIN_YELLOW = 6;
const uint8_t PIN_GREEN = 7;
const bool ACTIVE_LOW = false;
```

因为接法是 GPIO 输出高电平点亮 LED，所以 `ACTIVE_LOW = false` 正确。

推荐接线：

```text
ESP32 GPIO5  →  470Ω  →  红 LED 阳极
ESP32 GPIO6  →  470Ω  →  黄 LED 阳极
ESP32 GPIO7  →  470Ω  →  绿 LED 阳极

LED 共 GND   →  ESP32 GND
```

即使原玩具使用两节 AA 干电池供电，也仍然需要每路串联独立限流电阻。原因是改造后 LED 驱动源变成 ESP32 GPIO，原玩具电路中的限流方式可能已被绕过；不能依赖干电池内阻、弹簧/开关电阻或原 PCB 的不确定限流。`470Ω` 电阻偏安全，亮度不够时再考虑降到 `330Ω` 或 `220Ω`，不建议在 GPIO 直驱时低于 `220Ω`。

### 分步测试

1. **只测电源，不接 ESP32**
   - `14500` 接入充放电小板 `B+` / `B-`。
   - 用万用表确认 `OUT+` / `OUT-` 输出约 `5V`。
   - 拨动原玩具开关，确认开关后端开时约 `5V`，关时约 `0V`。
2. **接 ESP32 电源**
   - 开关后端 `5V` 接 ESP32 `5V/VIN`。
   - `OUT-` 接 ESP32 `GND`。
   - 上电确认 ESP32 正常启动，不异常发热、不反复重启。
3. **接 LED 共地**
   - LED 共 GND 接 ESP32 `GND`。
4. **逐路接 LED**
   - `GPIO5 → 470Ω → 红 LED 阳极`。
   - `GPIO6 → 470Ω → 黄 LED 阳极`。
   - `GPIO7 → 470Ω → 绿 LED 阳极`。
   - 建议接完一路测试一路，避免三路混线后排查困难。
5. **插电观察**
   - 插 USB 充电/供电后观察 10 分钟，确认充放电小板和电池不明显发烫。
   - 连续运行 30 分钟，确认 ESP32 不反复重启。
   - 如果小板烫手，停止使用并更换支持电源路径管理的模块。
   - 只有确认模块型号和数据手册支持边充边用后，才建议长期插电运行。

### 通电前检查表

- [ ] 电池确认为 `14500 3.7V Li-ion`，不是普通 `1.5V AA` 一次性锂电池。
- [ ] 电池正负极、充放电小板 `B+` / `B-` 没有接反。
- [ ] 小板输出端接的是 `OUT+` / `OUT-`，不是把电池直接接到 ESP32。
- [ ] ESP32 接的是 `5V` / `VIN`，不是 `3V3`。
- [ ] `OUT-`、ESP32 `GND`、LED 共 GND 已连在一起。
- [ ] 三路 GPIO 到 LED 阳极之间都串了独立 `470Ω` 限流电阻。
- [ ] 三路 LED 没有误接到 `5V` 输出。
- [ ] 若长期插电运行，充放电小板已确认支持边充边用或电源路径管理。
- [ ] 焊点在测试通过后再用绝缘胶带或 UV 胶覆盖。
- [ ] 电池仓内没有裸露导线、焊点或电阻引脚可能短路。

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
