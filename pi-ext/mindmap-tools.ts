import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";

// 必须与「启动本 agent 的后端」同源：默认由 SMM_PORT 推导本进程端口，
// 不再硬编码 8789（那是打包版实例，与浏览器在用的实例不是同一个进程，
// 读接口会命中另一份 _map_state → 看不到用户画布上的编辑）。
const API_BASE =
  process.env.SMM_API_BASE || `http://127.0.0.1:${process.env.SMM_PORT || "8789"}`;
const MAP_KEY = process.env.MAP_KEY || "";
const BRANCH_UID = process.env.BRANCH_UID || "";
const K = encodeURIComponent(MAP_KEY);
const B = encodeURIComponent(BRANCH_UID);

async function apiFetch(path: string, init?: RequestInit): Promise<string> {
  const url = `${API_BASE}${path}`;
  try {
    const resp = await fetch(url, { signal: AbortSignal.timeout(30000), ...init });
    if (!resp.ok) {
      return JSON.stringify({ error: `HTTP ${resp.status}`, url, body: await resp.text().catch(() => "") });
    }
    return await resp.text();
  } catch (err) {
    return JSON.stringify({ error: String(err), url });
  }
}

function truncate(text: string, maxLen: number = 8000): string {
  if (text.length <= maxLen) return text;
  return text.slice(0, maxLen) + `\n...[truncated, ${text.length - maxLen} chars omitted]`;
}

function stripHtml(html: string): string {
  return html
    .replace(/<script[\s\S]*?<\/script>/gi, " ")
    .replace(/<style[\s\S]*?<\/style>/gi, " ")
    .replace(/<[^>]+>/g, " ")
    .replace(/&nbsp;/g, " ")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&amp;/g, "&")
    .replace(/[ \t]+/g, " ")
    .replace(/\n\s*\n+/g, "\n")
    .trim();
}

export default function (pi: ExtensionAPI) {
  // Tool 1: get_mindmap — outline skeleton (progressive disclosure entry)
  pi.registerTool({
    name: "get_mindmap",
    label: "Get Mindmap Outline",
    description:
      "获取脑图的骨架结构：全部节点（含 #uid），文本截断到 60 字符、备注只显示〔含备注〕标记。修改脑图前先调本工具拿最新 uid。" +
      "默认只返回你绑定的分支（分支根及其子孙）。" +
      "scope=\"map\" 可看本图整图（**只读**，用于参考其他分支）；map_key 可看其他脑图（**只读**，先调 list_maps 确认文件名）。" +
      "只读视图一律不能写入——改图仍然只能改你自己的分支。需要完整文本/备注时调 get_subtree(uid)。",
    parameters: Type.Object({
      scope: Type.Optional(Type.String({
        description: "读取范围：省略=branch（你绑定的分支）；map=本图整图（只读）",
      })),
      map_key: Type.Optional(Type.String({
        description: "跨脑图只读：目标脑图文件名（如 ros.smm.json），先用 list_maps 确认。跨图一律只读",
      })),
    }),
    async execute(_toolCallId: string, params: { scope?: string; map_key?: string }) {
      const target = String((params && params.map_key) || "").trim();
      const scope = String((params && params.scope) || "").trim();
      if (target && target !== MAP_KEY) {
        const raw = await apiFetch(`/api/mindmap/peek?key=${encodeURIComponent(target)}`);
        return { content: [{ type: "text" as const, text: truncate(raw, 16000) }], details: {} };
      }
      if (scope === "map") {
        const raw = await apiFetch(`/api/mindmap/peek?key=${K}`);
        return { content: [{ type: "text" as const, text: truncate(raw, 16000) }], details: {} };
      }
      const raw = await apiFetch(`/api/mindmap/outline?key=${K}&branch=${B}`);
      return { content: [{ type: "text" as const, text: truncate(raw, 16000) }], details: {} };
    },
  });

  // Tool 1b: list_maps — 跨图只读前先确认目标文件名
  pi.registerTool({
    name: "list_maps",
    label: "List Mindmaps",
    description:
      "列出本机可读的脑图文件（文件名 + 节点数 + 修改时间），供 get_mindmap/get_subtree 的 map_key 参数使用。仅只读查看，不能切换当前工作图。",
    parameters: Type.Object({}),
    async execute() {
      const raw = await apiFetch(`/api/maps`);
      return { content: [{ type: "text" as const, text: truncate(raw, 8000) }], details: {} };
    },
  });

  // Tool 1c: list_agents — 看这张图/别的图上有哪些助理（跨图编排的入口）
  pi.registerTool({
    name: "list_agents",
    label: "List Agents",
    description:
      "列出某张脑图上的 AI 助理（root + 各分支）：handle 短码、branch_uid、分支名、是否正在回复。" +
      "handle 是给人用的短标识（如 @ns0e0）——用户说“@ns0e0 那个助理”时直接拿它调其它工具。" +
      "ask_agent 的 branch_uid / handle 从这里取。可跨脑图查（只读）。",
    parameters: Type.Object({
      map_key: Type.Optional(Type.String({ description: "目标脑图文件名；省略 = 当前这张图" })),
    }),
    async execute(_toolCallId: string, params: { map_key?: string }) {
      const target = String((params && params.map_key) || MAP_KEY).trim();
      const raw = await apiFetch(`/api/chat/${encodeURIComponent(target)}/agents`);
      return { content: [{ type: "text" as const, text: truncate(raw, 8000) }], details: {} };
    },
  });

  // Tool 1d: ask_agent — 委派给别的助理（A→B→A 多轮编排）
  // 交接包是必填结构化字段，不是自由文本：直接回答「让对方读全部上下文」的泥坑。
  pi.registerTool({
    name: "ask_agent",
    label: "Ask Another Agent",
    description:
      "把活交给另一个节点助理（它可以改自己分支的图），同步等它跑完并返回结构化回执" +
      "（status / summary / changes / open_questions）。同一回合可以多次调用，实现 A→B→A 多轮编排。" +
      "交接包必须结构化：goal / tried / blocker / evidence / ask——只给结论和卡点，不要复述你的完整上下文。" +
      "后端会做循环检测、层数限制和超时传播，被拒时不要重试同一条链。",
    parameters: Type.Object({
      goal: Type.String({ description: "要达成什么（一句话）" }),
      ask: Type.String({ description: "要对方具体做什么：判断 / 改图 / 调研" }),
      branch_uid: Type.Optional(Type.String({
        description: "目标助理的 branch_uid（来自 list_agents；省略或空串 = 该图 root 助理）",
      })),
      handle: Type.Optional(Type.String({
        description: "目标助理短码（如 @ns0e0，来自 list_agents / 用户双击分支标签复制），与 branch_uid 二选一",
      })),
      tried: Type.Optional(Type.String({ description: "你已经试过什么、各自结果如何" })),
      blocker: Type.Optional(Type.String({ description: "具体卡在哪：报错原文 / 不一致的现象 / 复现步骤" })),
      evidence: Type.Optional(Type.String({ description: "证据：文件:行、节点 uid、命令、日志片段" })),
      map_key: Type.Optional(Type.String({ description: "目标脑图文件名；省略 = 当前这张图（跨图可用）" })),
      timeout: Type.Optional(Type.Number({ description: "最长等待秒数（默认 300；后端会按上游剩余预算收紧）" })),
    }),
    async execute(
      _toolCallId: string,
      params: {
        goal: string;
        ask: string;
        branch_uid?: string;
        handle?: string;
        tried?: string;
        blocker?: string;
        evidence?: string;
        map_key?: string;
        timeout?: number;
      },
    ) {
      const target = String(params.map_key || MAP_KEY).trim();
      const wait = Math.min(Math.max(Number(params.timeout) || 300, 30), 1800);
      // 短码 → branch_uid：用户说“@ns0e0 那个助理”时不用背 UUID
      let branch = String(params.branch_uid || "").trim();
      const handle = String(params.handle || "").trim().replace(/^@/, "");
      if (handle && !branch) {
        const rr = await apiFetch(
          `/api/agent/resolve?map_key=${encodeURIComponent(target)}&handle=${encodeURIComponent(handle)}`,
        );
        try {
          const parsed = JSON.parse(rr);
          if (parsed && parsed.error) {
            return { content: [{ type: "text" as const, text: rr }], details: {} };
          }
          branch = String(parsed.branch_uid || "");
        } catch (_) {
          return { content: [{ type: "text" as const, text: rr }], details: {} };
        }
      }
      const body = {
        map_key: target,
        branch_uid: branch,
        timeout: wait,
        brief: {
          goal: params.goal || "",
          tried: params.tried || "",
          blocker: params.blocker || "",
          evidence: params.evidence || "",
          ask: params.ask || "",
        },
        // 旧版后端只认 message（不认 brief），新版优先 brief——两份都发，兼容两版服务
        message:
          `【目标】${params.goal || ""}\n` +
          `【已试过】${params.tried || "（未提供）"}\n` +
          `【卡在哪】${params.blocker || "（未提供）"}\n` +
          `【证据】${params.evidence || "（未提供）"}\n` +
          `【要你做什么】${params.ask || ""}\n\n` +
          "交接约定：只给结论、证据和要对方做的事，不要索取或复述发起方的完整上下文。" +
          "完成后必须在回复末尾附一个 JSON 回执块：" +
          '{"status":"ok|blocked|partial","summary":"一句结论","changes":[],"evidence":[],"open_questions":[]}',
        // 后端据此续接调用链（stack / depth / deadline），模型填不进来
        caller_map_key: MAP_KEY,
        caller_branch_uid: BRANCH_UID,
      };
      const raw = await apiFetch(`/api/agent/task`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
        signal: AbortSignal.timeout((wait + 60) * 1000),
      });
      // 回执不合规时提醒上游：别把后端兜底的 summary 当成对方真的确认过
      let text = raw;
      try {
        const parsed = JSON.parse(raw);
        if (parsed && parsed.ok && parsed.receipt_valid === false) {
          parsed._hint = "目标助理没按约定输出 JSON 回执，receipt 是后端兜底的（status 一律 partial）——请核对 reply 再决定下一步";
          text = JSON.stringify(parsed);
        }
      } catch {
        // 非 JSON（例如 HTTP 错误）原样返回
      }
      return { content: [{ type: "text" as const, text: truncate(text, 12000) }], details: {} };
    },
  });

  // ─── 协作台（open_collab / append_collab / collab_overview）──────────────
  // 设计：根上只放「索引」（算出来，不存节点）；正文挂在**具体问题节点**下的
  // 「协作台」子节点里，四栏 = 参与者 / 建议 / 实现 / 回执。
  // 形态用**命名约定**（stripHtml 后精确等于“协作台”），不用 data 标记位：
  // 后端 slim_tree 不透传自定义 data.*，命名约定能零后端改动直接跑，
  // 也容错用户在画布上手动建同名节点。
  const COLLAB_TITLE = "协作台";
  const COLLAB_SECTIONS = ["参与者", "建议", "实现", "回执"];

  function nowStamp(): string {
    const d = new Date();
    const p = (n: number) => String(n).padStart(2, "0");
    return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
  }

  /** 把纯文本转义后再进脑图：直接写 `<15s` 会被富文本当标签吃掉。 */
  function esc(s: string): string {
    return String(s || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
  }

  function parseOutlineLine(line: string): { indent: number; uid: string; text: string } {
    const indent = line.match(/^\s*/)?.[0].length || 0;
    const uidMatch = line.match(/\s+#([^\s〔\[]+)/);
    const uid = uidMatch ? uidMatch[1] : "";
    const text = line
      .replace(/^\s*-\s*/, "")
      .replace(/\s+#[^\s〔\[]+.*$/, "")
      .replace(/\s*\[\d+子\].*$/, "")
      .trim();
    return { indent, uid, text };
  }

  function parseApplyError(raw: string): string | null {
    try {
      const parsed = JSON.parse(raw);
      if (parsed?.error) return String(parsed.error);
      if (Array.isArray(parsed?.errors) && parsed.errors.length > 0 && !parsed.applied) {
        return String(parsed.errors[0]);
      }
    } catch {}
    return null;
  }

  /** 从 outline 文本里找某节点下的直接子节点（只解析一层）。 */
  function directChildren(outline: string, parentUid: string): { text: string; uid: string }[] {
    const lines = outline.split("\n");
    let depth = -1;
    let childIndent = -1;
    const out: { text: string; uid: string }[] = [];
    for (const line of lines) {
      if (!line.trim()) continue;
      const { indent, uid, text } = parseOutlineLine(line);
      if (depth === -1) {
        if (uid === parentUid) depth = indent;
        continue;
      }
      if (indent <= depth) break;
      if (childIndent === -1) childIndent = indent;
      if (indent === childIndent && uid) out.push({ text, uid });
    }
    return out;
  }

  async function findCollab(nodeUid: string): Promise<{ collabUid: string; sections: Record<string, string> } | null> {
    const raw = await apiFetch(
      `/api/mindmap/subtree?key=${K}&uid=${encodeURIComponent(nodeUid)}&branch=${B}`,
    );
    let tree = "";
    try {
      tree = JSON.parse(raw).tree || "";
    } catch {
      return null;
    }
    const kids = directChildren(tree, nodeUid);
    const collab = kids.find((k) => k.text === COLLAB_TITLE);
    if (!collab) return null;
    const sections: Record<string, string> = {};
    for (const c of directChildren(tree, collab.uid)) {
      if (COLLAB_SECTIONS.includes(c.text)) sections[c.text] = c.uid;
    }
    return { collabUid: collab.uid, sections };
  }

  // Tool: get_agent_history — 用短码快速看某个助理到底聊了什么
  pi.registerTool({
    name: "get_agent_history",
    label: "Get Agent History",
    description:
      "读某个 AI 助理的聊天记录（按 handle 短码或 branch_uid），返回其节点路径 + 最近若干条消息。" +
      "用户说“@ns0e0 那个助理在聊什么”时用它，不要让对方读完整会话文件。" +
      "可跨脑图（传 map_key）。",
    parameters: Type.Object({
      handle: Type.Optional(Type.String({ description: "助理短码（如 @ns0e0 / ns0e0，来自 list_agents 或双击分支标签复制）" })),
      branch_uid: Type.Optional(Type.String({ description: "或用 branch_uid 指定（与 handle 二选一）" })),
      map_key: Type.Optional(Type.String({ description: "目标脑图文件名；省略 = 当前这张图" })),
      limit: Type.Optional(Type.Number({ description: "返回最近多少条消息，默认 30，上限 200" })),
    }),
    async execute(_toolCallId: string, params: { handle?: string; branch_uid?: string; map_key?: string; limit?: number }) {
      const target = String(params.map_key || MAP_KEY).trim();
      const q =
        `map_key=${encodeURIComponent(target)}` +
        `&handle=${encodeURIComponent(String(params.handle || "").trim())}` +
        `&branch=${encodeURIComponent(String(params.branch_uid || "").trim())}` +
        `&limit=${Number(params.limit) || 30}`;
      const raw = await apiFetch(`/api/agent/history?${q}`);
      return { content: [{ type: "text" as const, text: truncate(raw, 14000) }], details: {} };
    },
  });

  // Tool: open_collab — 在目标节点下建（或复用）协作台四栏模板
  pi.registerTool({
    name: "open_collab",
    label: "Open Collaboration Desk",
    description:
      "在指定节点下建（已存在则复用）一个「协作台」子结构：参与者 / 建议 / 实现 / 回执 四栏。" +
      "建议与实现必须挂在**具体问题节点**下（不是根上）——否则回头读图要跳回根翻日志。幂等：重复调用不会建第二个。" +
      "节点 uid 省略时默认开在你绑定的分支根上。目标在分支外会被后端拒绝——那时应该用 ask_agent 委派给那个分支的助理。",
    parameters: Type.Object({
      node_uid: Type.Optional(Type.String({ description: "挂在哪个问题节点下；省略=你绑定的分支根" })),
      participants: Type.Optional(
        Type.Array(Type.String({ description: "参与者名称，如 Antigravity / Codex / 分支助理" })),
      ),
    }),
    async execute(_toolCallId: string, params: { node_uid?: string; participants?: string[] }) {
      const target = String(params.node_uid || BRANCH_UID || "").trim();
      if (!target) {
        return { content: [{ type: "text" as const, text: JSON.stringify({ error: "无法确定目标节点：本会话没有绑定分支，请显式传 node_uid" }) }], details: {} };
      }
      const existing = await findCollab(target);
      if (existing) {
        return {
          content: [{
            type: "text" as const,
            text: JSON.stringify({ created: false, node_uid: target, collab_uid: existing.collabUid, sections: existing.sections }),
          }],
          details: {},
        };
      }
      const people = (params.participants && params.participants.length ? params.participants : ["owner", "分支助理"])
        .map((p) => esc(p));
      const ops = [{
        action: "add",
        parent_uid: target,
        text: COLLAB_TITLE,
        ref: "collab",
        children: COLLAB_SECTIONS.map((name) => ({
          text: name,
          children: name === "参与者" ? people.map((p) => ({ text: p })) : [],
        })),
      }];
      const raw = await apiFetch(`/api/mindmap/apply_ops`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ key: MAP_KEY, ops, branch_uid: BRANCH_UID }),
      });
      const err = parseApplyError(raw);
      const after = err ? null : await findCollab(target);
      if (err || !after) {
        return {
          isError: true,
          content: [{
            type: "text" as const,
            text: JSON.stringify({
              created: false,
              node_uid: target,
              error: err || "协作台创建失败",
              apply: truncate(raw, 800),
            }),
          }],
          details: {},
        };
      }
      return {
        content: [{
          type: "text" as const,
          text: JSON.stringify({
            created: true,
            node_uid: target,
            collab_uid: after.collabUid,
            sections: after.sections,
            apply: truncate(raw, 800),
          }),
        }],
        details: {},
      };
    },
  });

  // Tool: append_collab — 往协作台的某一栏追加一条（自动加时间戳与作者）
  pi.registerTool({
    name: "append_collab",
    label: "Append To Collaboration Desk",
    description:
      "往协作台某栏追加一条。section 只能是 参与者 / 建议 / 实现 / 回执。自动加 [MM-DD HH:mm][作者] 前缀——" +
      "外部 AI 提的建议要标清作者（例如 Antigravity），否则三个月后分不清哪条是谁拍的板。" +
      "协作台不存在时会自动先建。文本里的 < > & 会自动转义，不会写丢。",
    parameters: Type.Object({
      node_uid: Type.String({ description: "协作台挂在哪个问题节点下" }),
      section: Type.String({ description: "参与者 / 建议 / 实现 / 回执" }),
      text: Type.String({ description: "要写的结论（一句话最好）" }),
      author: Type.Optional(Type.String({ description: "作者：Antigravity / Codex / 分支助理 / owner" })),
      status: Type.Optional(Type.String({ description: "仅回执用：ok / partial / blocked" })),
    }),
    async execute(
      _toolCallId: string,
      params: { node_uid: string; section: string; text: string; author?: string; status?: string },
    ) {
      const section = String(params.section || "").trim();
      if (!COLLAB_SECTIONS.includes(section)) {
        return { content: [{ type: "text" as const, text: JSON.stringify({ error: `section 必须是 ${COLLAB_SECTIONS.join(" / ")}` }) }], details: {} };
      }
      const nodeUid = String(params.node_uid || "").trim();
      if (!nodeUid) {
        return { content: [{ type: "text" as const, text: JSON.stringify({ error: "需要 node_uid" }) }], details: {} };
      }
      let collab = await findCollab(nodeUid);
      if (!collab) {
        // 先建台（复用 open_collab 的模板逻辑）
        const ops = [{
          action: "add",
          parent_uid: nodeUid,
          text: COLLAB_TITLE,
          ref: "collab",
          children: COLLAB_SECTIONS.map((name) => ({
            text: name,
            children: name === "参与者" ? [{ text: esc(params.author || "owner") }] : [],
          })),
        }];
        await apiFetch(`/api/mindmap/apply_ops`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ key: MAP_KEY, ops, branch_uid: BRANCH_UID }),
        });
        collab = await findCollab(nodeUid);
        if (!collab) {
          return { content: [{ type: "text" as const, text: JSON.stringify({ error: "协作台创建失败（可能目标节点在分支外，或正在被人类编辑）" }) }], details: {} };
        }
      }
      const sectionUid = collab.sections[section];
      if (!sectionUid) {
        return { content: [{ type: "text" as const, text: JSON.stringify({ error: `协作台里没有「${section}」栏`, sections: collab.sections }) }], details: {} };
      }
      const author = String(params.author || "分支助理").trim();
      const status = section === "回执" ? `[${String(params.status || "ok").trim()}]` : "";
      const entry = `[${nowStamp()}][${esc(author)}]${status} ${esc(params.text || "")}`;
      const raw = await apiFetch(`/api/mindmap/apply_ops`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          key: MAP_KEY,
          ops: [{ action: "add", parent_uid: sectionUid, text: entry }],
          branch_uid: BRANCH_UID,
        }),
      });
      const err = parseApplyError(raw);
      if (err) {
        return {
          isError: true,
          content: [{ type: "text" as const, text: JSON.stringify({ ok: false, node_uid: nodeUid, section, error: err, apply: truncate(raw, 600) }) }],
          details: {},
        };
      }
      return { content: [{ type: "text" as const, text: JSON.stringify({ ok: true, node_uid: nodeUid, section, entry, apply: truncate(raw, 600) }) }], details: {} };
    },
  });

  // Tool: collab_overview — 根上那个「索引」，算出来而不是存节点
  pi.registerTool({
    name: "collab_overview",
    label: "Collaboration Overview",
    description:
      "扫描整张脑图的「协作台」，给出索引：哪个问题节点下开过台、各栏有几条、最新一条回执状态。" +
      "总览是**算出来的**，不存成节点——否则必然跟真实状态不同步。",
    parameters: Type.Object({}),
    async execute() {
      const raw = await apiFetch(`/api/mindmap/peek?key=${K}`);
      let tree = "";
      try {
        tree = JSON.parse(raw).tree || "";
      } catch {
        return { content: [{ type: "text" as const, text: "读取脑图失败" }], details: {} };
      }
      const lines = tree.split("\n");
      const found: any[] = [];
      for (let i = 0; i < lines.length; i++) {
        const line = lines[i];
        if (!line.trim()) continue;
        const { indent, uid: ownUid, text } = parseOutlineLine(line);
        if (text !== COLLAB_TITLE || !ownUid) continue;
        // 向上一层找挂载节点
        let parentText = "";
        let parentUid = "";
        for (let j = i - 1; j >= 0; j--) {
          if (!lines[j].trim()) continue;
          const p = parseOutlineLine(lines[j]);
          if (p.indent < indent) {
            parentText = p.text;
            parentUid = p.uid;
            break;
          }
        }
        const sections: Record<string, { count: number; last: string }> = {};
        let sectionIndent = -1;
        let itemIndent = -1;
        let current = "";
        for (let j = i + 1; j < lines.length; j++) {
          if (!lines[j].trim()) continue;
          const { indent: sIndent, text: sText } = parseOutlineLine(lines[j]);
          if (sIndent <= indent) break;
          if (COLLAB_SECTIONS.includes(sText) && (sectionIndent === -1 || sIndent === sectionIndent)) {
            sectionIndent = sIndent;
            itemIndent = -1;
            current = sText;
            sections[current] = { count: 0, last: "" };
            continue;
          }
          if (current && sIndent > sectionIndent) {
            if (itemIndent === -1) itemIndent = sIndent;
            if (sIndent === itemIndent) {
              sections[current].count += 1;
              sections[current].last = sText;
            }
          }
        }
        found.push({ parent: parentText, parent_uid: parentUid, collab_uid: ownUid, sections });
      }
      return {
        content: [{
          type: "text" as const,
          text: found.length
            ? JSON.stringify({ total: found.length, desks: found }, null, 2)
            : "这张图还没有协作台。用 open_collab(node_uid) 在具体问题节点下开一个。",
        }],
        details: {},
      };
    },
  });

  // Tool 2: get_subtree — full subtree detail with breadcrumb path
  pi.registerTool({
    name: "get_subtree",
    label: "Get Subtree Detail",
    description:
      "获取指定节点（uid）的完整子树：面包屑路径 + 完整文本和备注（不截断）。若你绑定分支，uid 必须是你分支内的节点（分支根或其后代），分支外的 uid 会被拒绝。脑图很大时先用 get_mindmap 拿骨架定位，再调本工具展开目标分支细节。",
    parameters: Type.Object({
      uid: Type.String({ description: "目标节点 uid（来自 get_mindmap / get_mindmap_diff 的 #uid）" }),
      map_key: Type.Optional(Type.String({
        description: "跨脑图/整图只读：目标脑图文件名（省略则在你绑定的分支内查找，受分支权限约束）",
      })),
    }),
    async execute(_toolCallId: string, params: { uid: string; map_key?: string }) {
      const target = String((params && params.map_key) || "").trim();
      if (target) {
        const raw = await apiFetch(
          `/api/mindmap/peek_subtree?key=${encodeURIComponent(target)}&uid=${encodeURIComponent(params.uid)}`,
        );
        return { content: [{ type: "text" as const, text: truncate(raw, 16000) }], details: {} };
      }
      const raw = await apiFetch(`/api/mindmap/subtree?key=${K}&uid=${encodeURIComponent(params.uid)}&branch=${B}`);
      return { content: [{ type: "text" as const, text: truncate(raw, 16000) }], details: {} };
    },
  });

  // Tool 3: get_mindmap_diff — incremental changes since last sync
  pi.registerTool({
    name: "get_mindmap_diff",
    label: "Get Mindmap Diff",
    description:
      "获取脑图自上次同步以来的增量变化（新增/删除/修改的节点列表）。每次收到用户消息后先调它跟上用户思路；首轮返回骨架（结构完整、文本截断，细节用 get_subtree）。",
    parameters: Type.Object({}),
    async execute() {
      const raw = await apiFetch(`/api/mindmap/diff?key=${K}&branch=${B}`);
      return { content: [{ type: "text" as const, text: truncate(raw, 16000) }], details: {} };
    },
  });

  // Tool 3: get_node_image — 看节点图片（多模态，返回真实图片给模型）
  pi.registerTool({
    name: "get_node_image",
    label: "Get Node Image",
    description:
      "读取某个节点上的图片，直接把图片内容返回给你看（多模态）。get_mindmap / get_subtree 里标了〔含图片〕的节点才用；uid 必须在你的分支内。图片很大时只用于理解内容，不要尝试把 base64 抄进文本。",
    parameters: Type.Object({
      uid: Type.String({ description: "目标节点 uid（来自 get_mindmap / get_subtree / get_mindmap_diff）" }),
    }),
    async execute(_toolCallId: string, params: { uid: string }) {
      const raw = await apiFetch(
        `/api/mindmap/node_image?key=${K}&uid=${encodeURIComponent(params.uid)}&branch=${B}`
      );
      let res: any = null;
      try {
        res = JSON.parse(raw);
      } catch (_) {}
      if (!res || res.error) {
        return {
          content: [{ type: "text" as const, text: `读取节点图片失败：${res?.error || raw}` }],
          details: {},
          isError: true,
        };
      }
      return {
        content: [
          {
            type: "text" as const,
            text: `节点「${res.text || res.uid}」的图片（${res.mime}，${res.width}x${res.height}）`,
          },
          { type: "image" as const, data: res.data, mimeType: res.mime },
        ],
        details: {},
      };
    },
  });

  // Tool 4: get_background — user-written background info for this map
  pi.registerTool({
    name: "get_background",
    label: "Get Background",
    description: "读取用户为该脑图编写的背景信息，帮助理解脑图主题和上下文。",
    parameters: Type.Object({}),
    async execute() {
      const raw = await apiFetch(`/api/background?name=${K}`);
      return { content: [{ type: "text" as const, text: truncate(raw, 4000) }], details: {} };
    },
  });

  // Tool 4: update_mindmap — incremental ops (PREFERRED for small edits)
  pi.registerTool({
    name: "update_mindmap",
    label: "Update Mindmap",
    description:
      "增量修改脑图（首选）。ops 数组：" +
      "{action:'update_text',uid,text} 改节点文本；" +
      "{action:'add',parent_uid|parent_ref,text,children?,index?,ref?,image?,note?} 新增子节点/子树，ref 给新节点起临时名供同批次后续 op 引用，image 可直接给新节点配图；" +
      "{action:'set_image',uid,source,imageTitle?} 给节点加/换/删图片（source 为空 = 删图）；" +
      "{action:'delete',uid} 删除节点；" +
      "{action:'move',uid,new_parent_uid|new_parent_ref,index?} 移动节点。" +
      "小改动只发对应 op，不要给整棵树。" +
      "图片：source 可以是本地文件绝对路径（如 /tmp/chart.png）、http(s) URL 或 data URL；" +
      "支持 png/jpeg/gif/webp/bmp，单张 ≤8MB。要画图就先用 bash 跑脚本（matplotlib 可用）生成 png 再 set_image，不要手写 base64。" +
      "⚠️ 若你绑定分支，只能操作你分支内的节点（分支根及其子孙），涉及分支外节点会被后端拒绝；且不能删除/移动你的分支根节点。",
    parameters: Type.Object({
      ops: Type.Array(Type.Object({
        action: Type.String({ description: "update_text / add / delete / move / set_image" }),
        uid: Type.Optional(Type.String({ description: "目标节点 uid（update_text/delete/move/set_image 必填）" })),
        parent_uid: Type.Optional(Type.String({ description: "父节点 uid（add 时与 parent_ref 二选一）" })),
        parent_ref: Type.Optional(Type.String({ description: "同批次前面 add 的 ref（add 时与 parent_uid 二选一）" })),
        new_parent_uid: Type.Optional(Type.String({ description: "新父节点 uid（move 必填）" })),
        new_parent_ref: Type.Optional(Type.String({ description: "新父节点 ref（move 时替代 new_parent_uid）" })),
        text: Type.Optional(Type.String({ description: "节点文本（update_text/add 必填）" })),
        index: Type.Optional(Type.Number({ description: "插入位置（add/move 可选，默认末尾）" })),
        ref: Type.Optional(Type.String({ description: "给新节点起临时名（add 可选），同批次可引用" })),
        image: Type.Optional(Type.String({ description: "图片源（add 可选）：本地路径 / http(s) URL / data URL" })),
        source: Type.Optional(Type.String({ description: "图片源（set_image 必填，空串 = 删除图片）：本地路径 / http(s) URL / data URL" })),
        imageTitle: Type.Optional(Type.String({ description: "图片悬停标题（可选）" })),
        note: Type.Optional(Type.String({ description: "节点备注 HTML（add 可选）" })),
        children: Type.Optional(Type.Array(Type.Object({}, { additionalProperties: true }), { description: "子树（add 可选），递归 {text, children, image?}" })),
      })),
    }),
    async execute(_toolCallId: string, params: { ops: any[] }) {
      const raw = await apiFetch(`/api/mindmap/apply_ops`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ key: MAP_KEY, ops: params.ops, branch_uid: BRANCH_UID }),
      });
      // 解析结果，将 skipped_human_editing 转为人类可读的提示
      let text = truncate(raw, 2000);
      try {
        const result = JSON.parse(raw);
        if (result.skipped_human_editing && result.skipped_human_editing.length) {
          text += "\n⚠️ 以下节点正在被用户编辑，已跳过：" + result.skipped_human_editing.join(", ") + "。请稍后重试这些节点的修改。";
        }
      } catch (_) {}
      const isErr = raw.includes('"error"');
      return { content: [{ type: "text" as const, text }], details: {}, isError: isErr };
    },
  });

  // Tool 5: replace_mindmap — full tree replacement (ONLY for large restructures)
  pi.registerTool({
    name: "replace_mindmap",
    label: "Replace Mindmap",
    description:
      "整树替换脑图（仅在大范围重构时使用，小改动请用 update_mindmap）。root 必须是完整新树根节点；未改动节点的 uid 必须原样保留，其余字段系统会自动保留。⚠️ 若你绑定分支，此工具不可用（后端会拒绝整树替换）；大范围重构请分多次 update_mindmap 增量完成。",
    parameters: Type.Object({
      root: Type.Object({}, { additionalProperties: true, description: "完整的新树根节点 {data:{text,...}, children:[...]}" }),
    }),
    async execute(_toolCallId: string, params: { root: any }) {
      const raw = await apiFetch(`/api/mindmap/apply`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ key: MAP_KEY, tree: params.root, branch_uid: BRANCH_UID }),
      });
      const isErr = raw.includes('"error"');
      return { content: [{ type: "text" as const, text: truncate(raw, 2000) }], details: {}, isError: isErr };
    },
  });

  // Tool 5: web_fetch — fetch a URL and return readable text
  pi.registerTool({
    name: "web_fetch",
    label: "Web Fetch",
    description:
      "抓取指定 URL 的网页内容并返回纯文本（去 HTML 标签，截断 8000 字符）。用于调研时阅读文档、博客、GitHub 页面等。",
    parameters: Type.Object({
      url: Type.String({ description: "要抓取的完整 URL（http/https）" }),
    }),
    async execute(_toolCallId: string, params: { url: string }) {
      try {
        const resp = await fetch(params.url, {
          signal: AbortSignal.timeout(20000),
          headers: { "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) mindmap-assistant" },
        });
        if (!resp.ok) {
          return {
            content: [{ type: "text" as const, text: JSON.stringify({ error: `HTTP ${resp.status}`, url: params.url }) }],
            details: {},
            isError: true,
          };
        }
        const html = await resp.text();
        return { content: [{ type: "text" as const, text: truncate(stripHtml(html)) }], details: {} };
      } catch (e: any) {
        return {
          content: [{ type: "text" as const, text: JSON.stringify({ error: String(e?.message || e), url: params.url }) }],
          details: {},
          isError: true,
        };
      }
    },
  });
}
