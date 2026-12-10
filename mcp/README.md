# CoMind MCP Server

把 CoMind 脑图能力暴露成 **[MCP](https://modelcontextprotocol.io)** 工具。
**不绑定任何客户端**——凡是能装 MCP 的地方都能接：Codex CLI、Antigravity（CLI/App/Remote）、
GitHub Copilot、Claude Desktop、Cursor、Zed、Dify、n8n……同一份 server，换客户端只换配置方式。

这样你不再需要「在外部 AI 里写好答案，再复制粘贴进脑图」——它自己就能查节点、读子树，
并把要改的活儿**交给脑图里的 AI 助理**去改。

## 特点

- **零依赖**：只用 Python 标准库，不需要 `pip install mcp`
- **双传输**：`stdio`（本地 CLI 客户端，默认）+ `Streamable HTTP`（web/远程/容器里的客户端），
  协议层同一份逻辑，行为一致
- **薄转发**：所有操作打到本机 comind 服务（默认 `127.0.0.1:8789`），脑图逻辑只有一份
- **只读 + 委派**：本 server **不暴露任何写工具**。外部 AI 看得见、改不了；改图统一走
  `ask_agent` 交给脑图里的助理执行，写入留在助理的会话里可追溯

## 工具

| 工具 | 只读 | 说明 |
|---|---|---|
| `list_maps` | ✅ | 列出脑图（map_key / 节点数 / 修改时间）——**其他工具都要 map_key，先调它** |
| `search_nodes` | ✅ | 按关键词搜节点（可跨图），返回 uid / 路径 / 子节点数——只知道名字时用它定位 |
| `get_mindmap` | ✅ | 骨架（全部节点 + #uid，文本截断 60 字），大图导航入口 |
| `get_subtree` | ✅ | 某个 uid 的完整子树（不截断），含面包屑路径 |
| `get_background` | ✅ | 这张脑图的背景说明（主题/上下文/目标） |
| `list_agents` | ✅ | 列这张图上的 AI 助理（root + 各分支节点），给出 `branch_uid` 与 `@handle` |
| `get_agent_history` | ✅ | 按 `@handle` 或 `branch_uid` 读某个助理的聊天记录 |
| `ask_agent` | 委派 | **唯一的写入途径**：把任务交给指定助理执行（它可调研、思考、直接改图），同步返回回复 + 结构化回执 |

### 交接包是强制的，不是建议

`ask_agent` 的入参不是自由文本，而是五个字段（**`goal` 和 `ask` 必填**，缺一个就 400；其余三个可选）：

```jsonc
{
  "map_key": "xxx.smm.json",
  "branch_uid": "...",           // 省略 = 该图 root 助理
  "goal": "要达成什么",           // 必填
  "ask": "要它做什么",            // 必填
  "tried": "已试过什么",          // 可选
  "blocker": "卡在哪：报错/现象",   // 可选
  "evidence": "文件:行、uid、日志"  // 可选
}
```

目标助理必须在回复末尾附 JSON 回执 `{status, summary, changes, evidence, open_questions}`，
后端解析后回传 `receipt` + `receipt_valid`；没按约定输出的会被标 `false` 且只保留正文截断，
**不会把长上下文回灌给你**。

### 调用链防护（后端强制，模型填不进来）

嵌套委派时后端自动续接 trace，越界直接拒绝并返回错误码：

| 错误码 | 触发条件 |
|---|---|
| `cycle_detected` | 目标助理已在本调用链上（A→B→A） |
| `depth_exceeded` | 嵌套超过 3 层 |
| `hops_exceeded` | 单链累计超过 6 次委派 |
| `deadline_exceeded` | 上游剩余预算 < 15 秒 |

`busy` 是唯一可重试的情况（目标助理正在回另一头），退避 2~5 秒重试一次即可；其他错误换思路，别重试同一条链。

### 为什么写入要绕一层

外部 AI（Codex/Copilot）只拿到只读工具，**改不了脑图**。需要改的时候调 `ask_agent`，
由 CoMind 里的节点助理用自己的脑图工具执行：

```
Codex: search_nodes("Q2 分支") → get_subtree(uid)
     → ask_agent(map_key, branch_uid,
                 goal="把这里的结论整理成测试清单",
                 ask="在子节点里逐条写出来，每条可验证",
                 evidence="uid=..., 节点在 X 分支下")
     ← {receipt:{status,summary,changes,open_questions}, receipt_valid:true}
```

好处：写入始终发生在助理自己的分支会话里（有隔离、有历史、网页端能看到），外部客户端
不会绕过隔离直接改数据。

### ask_agent 的行为

- `branch_uid` 省略 → 交给这张图的 **root 助理**（视野=整张图）
- 指定 `branch_uid` → 交给那条分支的助理（它只能改自己分支，隔离与网页端一致）
- 同步等待：助理跑完一轮才返回（默认超时 300 秒，可传 `timeout`）
- 同一助理同时只接一个外部任务；若它正在网页端回复，会返回 `busy` 让你重试

## 两种传输怎么选

| 客户端形态 | 用哪种 | 例子 |
|---|---|---|
| 本机 CLI / 桌面应用（能起子进程） | **stdio** | Codex CLI、Antigravity CLI、Claude Desktop、Cursor |
| web 端 / 远程 agent / 容器 / 只能填 URL 的 | **HTTP** | Antigravity 的 remote agent、Dify、n8n、自建 web 面板 |

不确定就用 stdio——它是默认值，也是本地客户端兼容性最好的那个。

HTTP 模式启动：

```bash
python3 <CoMind>/mcp/comind_mcp.py --transport http --port 8799 --token 你的密钥
# 端点：http://127.0.0.1:8799/mcp
```

- 实现了 Streamable HTTP：`POST /mcp` 收发 JSON-RPC，`Accept: text/event-stream` 时走 SSE，
  通知回 `202`，`GET` 回 `405`（本 server 不主动推送），`DELETE` 终止会话
- 设了 `--token` 就必须带 `Authorization: Bearer <token>`；默认仅允许本机 `Origin`/`Host`，监听非本机地址必须配 `--token`
- 支持批量请求；浏览器跨域需显式传 `--cors-origin` 白名单（默认不开放）

客户端侧（Antigravity 为例，其他客户端同理只是字段名不同）：

```bash
agy mcp add --type http comind http://127.0.0.1:8799/mcp
```

## 客户端配置（stdio）

把 `command` 指向本文件即可（stdio 传输）。路径按你的实际位置替换。

### Antigravity CLI

```bash
agy mcp add comind python3 <CoMind>/mcp/comind_mcp.py
agy mcp list
```

### Codex CLI

```bash
codex mcp add comind -- python3 <CoMind>/mcp/comind_mcp.py
codex mcp list
```

（对应 `~/.codex/config.toml` 里的 `[mcp_servers.comind]`，手工写也行：）

```toml
[mcp_servers.comind]
command = "python3"
args = ["<CoMind>/mcp/comind_mcp.py"]
```

### GitHub Copilot CLI

```bash
copilot mcp add comind -- python3 <CoMind>/mcp/comind_mcp.py
```

或写进它读的 `mcp.json`：

```json
{
  "mcpServers": {
    "comind": {
      "command": "python3",
      "args": ["<CoMind>/mcp/comind_mcp.py"],
      "env": { "SMM_PORT": "8789" }
    }
  }
}
```

### Claude Desktop

`claude_desktop_config.json`：

```json
{
  "mcpServers": {
    "comind": {
      "command": "python3",
      "args": ["<CoMind>/mcp/comind_mcp.py"]
    }
  }
}
```

### pi（CoMind 自己的 agent 运行时）

```bash
pi mcp add comind -- python3 <CoMind>/mcp/comind_mcp.py
```

> 注意：CoMind 的网页端 agent 已经通过扩展拥有原生脑图工具，不需要再装这个 MCP（会重复）。

## 环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `SMM_API_BASE` | `http://127.0.0.1:8789` | comind 服务地址（优先于 `SMM_PORT`） |
| `SMM_PORT` | `8789` | 只给端口时的写法 |
| `COMIND_MCP_TIMEOUT` | `120` | 单次请求超时（秒），大图可能较慢 |
| `COMIND_MCP_TOKEN` | 空 | HTTP 传输的 Bearer token（等价于 `--token`） |

其他命令行参数：`--transport stdio|http`、`--host`、`--port`（默认 8799）、`--cors-origin`、`--version`、`--help`。

## 手工验证

不装客户端也能测，直接喂 JSON-RPC：

```bash
printf '%s\n' \
 '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"t","version":"1"}}}' \
 '{"jsonrpc":"2.0","method":"notifications/initialized"}' \
 '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"list_maps","arguments":{}}}' \
 | python3 mcp/comind_mcp.py
```

## 前置条件

comind 服务必须在跑（MCP server 只是转发）：

```bash
systemctl --user status comind    # 或 systemctl status comind
curl -s http://127.0.0.1:8789/api/health
```

---

# 双向协作：两个 MCP server 合起来用

```
                 ┌──────────────────────────────────────────┐
                 │  你在 CoMind 里聊天的节点 AI 助理         │
                 │  （branch_uid 隔离、有会话历史）          │
                 └───────┬──────────────────────▲───────────┘
                         │ ask_codex            │ ask_agent
                         │ （结构化 brief）      │ （委派任务 + 回执）
                         ▼                      │
                 ┌──────────────────────────────┴───────────┐
                 │  本机 Codex CLI（更强推理）               │
                 └──────────────────────────────────────────┘
```

## 两个 server

| 文件 | 给谁用 | 回答什么问题 |
|---|---|---|
| `comind_mcp.py` | Codex / Copilot / Claude Desktop | 「Codex 怎么读脑图、怎么把活派给助理」 |
| `codex_bridge.py` | CoMind 的 pi 会话（`pi mcp add codex …`） | 「助理卡住了怎么找 Codex 帮忙」 |

## 核心：交接包（brief）而不是上下文

外部 AI 需要知道「你要我干什么」，**不需要**知道「你前面聊了 200 轮」。

```
【目标】要解决什么（一句）
【已试过】做过哪些尝试、各自结果（含失败命令/日志关键行）
【卡在哪】具体现象：报错原文、不一致的输出、复现步骤
【证据】文件:行、日志片段、节点 uid、相关命令
【假设】你怀疑的原因（可以是多个）
【要它做什么】判断 / 写代码 / 给方案 / 直接给结论
【别重复】已经排除的路径
```

`codex_bridge.py` 硬限制 brief ≤ 8000 字符，超了截断并提示——故意的，逼你说清楚。

## 两条链路

**A. 助理卡住 → 找 Codex**

```
CoMind 助理:  codex_status()                    # 先确认可用
              ask_codex(brief="【目标】…【卡在哪】…")
              ← {ok, reply, elapsed, ...}
              把结论消化成脑图节点
```

**B. Codex 派活 → 助理执行**

```
Codex:  search_nodes / get_subtree              # 读
        list_agents(map_key)                    # 看能派给谁
        ask_agent(map_key, branch_uid,
                  goal="整理成测试清单", ask="写进子节点，每条可验证",
                  tried="...", blocker="...", evidence="...")
        ← {receipt:{status,summary,changes,open_questions}, receipt_valid, trace_id}
```

写入永远只发生在 B 链路（助理那一侧），A 链路只读 + 求建议。

## Codex 侧接入（`ask_codex` 需要它）

```bash
PI_CODING_AGENT_DIR=~/.comind/pi-agent pi mcp add codex \
  -- python3 <CoMind>/mcp/codex_bridge.py
PI_CODING_AGENT_DIR=~/.comind/pi-agent pi mcp list   # 应显示 codex: connected, 2 tools
```

> 注意 Codex 订阅额度：用尽时 `ask_codex` 会返回明确错误（含 `raw_output`），
> 不会让助理在雾里猜。也可以 `codex login` 换 API key 模式。

---

# agy（Antigravity）桥接

与 Codex 桥对称：`mcp/agy_bridge.py`，工具 `ask_agy` / `agy_status`。

```bash
# 注册（写入 ~/.comind/pi-agent/mcp.json，Windows 下为 %LOCALAPPDATA%\CoMind\pi-agent\mcp.json）
pi mcp add agy -- python3 <CoMind>/mcp/agy_bridge.py
```

## agy 的三个坑（实测记录）

1. **PATH 里没有 agy**：Linux 默认装在 `~/.local/bin/agy`，Windows 常见在 `%LOCALAPPDATA%\Programs\agy\agy.exe` 或 npm 全局目录。
   桥接会自动探测这些位置；也可 `AGY_BIN=/path/to/agy` 指定。
2. **出错时 exit code 仍是 0**：不能只靠返回码判断成败，必须读 `--output-format json` 的
   `status` / `error` 字段。
3. **`--print-timeout 60` 会被当子命令**：agy 要带单位（默认 `0s` = 等完成）。
   桥接直接不传这个参数，超时交给 subprocess 控制。

## 双向现状

```
CoMind 助理 ──ask_agy──→  agy（能用 agy 自己的 MCP，含 comind）
            ──ask_codex→  codex
agy        ──MCP(comind)──→  脑图工具 + ask_agent → 反过来派活给脑图助理
codex      ──MCP(comind)──→  同上
```

`agy mcp list` 显示 `comind stdio enabled` 即表示 agy→脑图 链路已打通。


---

# 分发与安装（重装 / 升级 / Windows 版）

这些资源已经随仓库与发布包一起分发：

```
CoMind/
├─ skills/socratic-tutor/SKILL.md       苏格拉底式教学（Jane Street 版，MIT）
├─ mcp/_mcp_common.py                   MCP 公共层（JSON-RPC / stdio / 跨平台 CLI 执行）
├─ mcp/comind_mcp.py                    给外部客户端用（只读 + 委派）
├─ mcp/codex_bridge.py                  助理 → Codex
├─ mcp/agy_bridge.py                    助理 → Antigravity
├─ scripts/install_pi_resources.py      跨平台资源安装器（Linux / Windows 共用）
└─ scripts/install-pi-resources.sh      Linux 包装脚本
```

Linux 的 `install.sh` / `update.sh` 与 Windows 的 `windows/install.ps1` 都会自动调用 `install_pi_resources.py`（发布包已包含 `skills/`、`mcp/` 和安装脚本）：

```bash
python3 scripts/install_pi_resources.py [APP_DIR]
```

它做两件事：
1. 把 `skills/*` 原子替换进 `$PI_CODING_AGENT_DIR/skills/`（Linux 默认 `~/.comind/pi-agent`，Windows 默认 `%LOCALAPPDATA%\CoMind\pi-agent`）
2. 把 `codex` / `agy` 两个桥合并进 `mcp.json`（保留用户改过的 timeout/env，修复失效脚本路径；损坏的 `mcp.json` 会备份为 `mcp.json.bak` 而不是覆盖清空）

> 注意：`comind_mcp.py` **不会**注册给 pi —— pi 侧已有原生脑图工具，再接一遍会出现两套。
> 它只给 Codex / agy / Claude Desktop 这类外部客户端用。

## 并行委派（`ask_agents_parallel`）

一次把多份任务同时交给不同分支助理，统一收回执——接住 agy/Codex 的并行子 agent 能力。

```json
POST /api/agent/tasks
{
  "timeout": 300,
  "tasks": [
    {"map_key": "杂项.smm.json", "handle": "@hpgls", "message": "查一下 192.168.0.58 的登录问题"},
    {"map_key": "ros.smm.json",  "handle": "@tv5a3", "message": "整理 git 树"}
  ]
}
→ {"total":2,"succeeded":2,"failed":0,"elapsed_sec":2.9,"results":[{...},{...}]}
```

设计要点：

| 点 | 说明 |
|---|---|
| **每个子任务独立调用链** | 不共享 `hops` 计数，否则 N 份任务会互相累加，六份就撞 `hops_exceeded` |
| **并发上限 8** | 防止一次拉起几十个 pi 进程把机器打满 |
| **同一助理仍串行** | 靠已有的 `_task_locks`，同分支并发会返回 `busy` |
| **单个失败不影响整批** | 异常被收进该任务的 `{error}`，其他任务照常返回 |

MCP 侧工具名 `ask_agents_parallel`（agy / Codex / Claude Desktop 都能调）。
