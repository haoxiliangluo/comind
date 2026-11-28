# CoMind MCP Server

把 CoMind 脑图能力暴露成 **[MCP](https://modelcontextprotocol.io)** 工具，让本机任意 MCP 客户端（Codex CLI / GitHub Copilot / Claude Desktop / Cursor…）直接读写脑图。

这样你不再需要「在 Codex 里写好答案，再复制粘贴进脑图」——Codex 自己就能查节点、读子树、改结构。

## 特点

- **零依赖**：只用 Python 标准库，不需要 `pip install mcp`
- **薄转发**：所有操作打到本机 comind 服务（默认 `127.0.0.1:8790`），脑图逻辑只有一份
- **只读开关**：`COMIND_MCP_READONLY=1` 时隐藏 `update_mindmap`

## 工具

| 工具 | 只读 | 说明 |
|---|---|---|
| `list_maps` | ✅ | 列出脑图（map_key / 节点数 / 修改时间）——**其他工具都要 map_key，先调它** |
| `search_nodes` | ✅ | 按关键词搜节点（可跨图），返回 uid / 路径 / 子节点数——只知道名字时用它定位 |
| `get_mindmap` | ✅ | 骨架（全部节点 + #uid，文本截断 60 字），大图导航入口 |
| `get_subtree` | ✅ | 某个 uid 的完整子树（不截断），含面包屑路径 |
| `get_background` | ✅ | 这张脑图的背景说明（主题/上下文/目标） |
| `update_mindmap` | ❌ | 增量改图：`update_text` / `add` / `delete` / `move` / `set_image` |

### 写入语义（重要）

`update_mindmap` 的 `branch_uid` 参数决定写入范围：

- **省略 `branch_uid`** → 等价 root 权限，可改整张脑图（默认，适合你在终端里主动派活）
- **传 `branch_uid`** → 只能改该分支子树内的节点，越界操作报错

CoMind 内部的分支 agent 用的是后一种（后端强制注入），所以网页端的隔离不受这个 MCP 影响。

## 客户端配置

把 `command` 指向本文件即可（stdio 传输）。路径按你的实际位置替换。

### Codex CLI

```bash
codex mcp add comind -- python3 /home/movexbot/CoMind/mcp/comind_mcp.py
codex mcp list
```

（对应 `~/.codex/config.toml` 里的 `[mcp_servers.comind]`，手工写也行：）

```toml
[mcp_servers.comind]
command = "python3"
args = ["/home/movexbot/CoMind/mcp/comind_mcp.py"]
```

### GitHub Copilot CLI

```bash
copilot mcp add comind -- python3 /home/movexbot/CoMind/mcp/comind_mcp.py
```

或写进它读的 `mcp.json`：

```json
{
  "mcpServers": {
    "comind": {
      "command": "python3",
      "args": ["/home/movexbot/CoMind/mcp/comind_mcp.py"],
      "env": { "SMM_PORT": "8790" }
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
      "args": ["/home/movexbot/CoMind/mcp/comind_mcp.py"]
    }
  }
}
```

### pi（CoMind 自己的 agent 运行时）

```bash
pi mcp add comind -- python3 /home/movexbot/CoMind/mcp/comind_mcp.py
```

> 注意：CoMind 的网页端 agent 已经通过扩展拥有原生脑图工具，不需要再装这个 MCP（会重复）。

## 环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `SMM_API_BASE` | `http://127.0.0.1:8790` | comind 服务地址（优先于 `SMM_PORT`） |
| `SMM_PORT` | `8790` | 只给端口时的写法 |
| `COMIND_MCP_READONLY` | 空 | `1`/`true` 时隐藏 `update_mindmap` |
| `COMIND_MCP_TIMEOUT` | `120` | 单次请求超时（秒），大图可能较慢 |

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
curl -s http://127.0.0.1:8790/api/health
```
