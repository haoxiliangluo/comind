/* ai-assistant.js — 脑图 AI 助理（pi agent 后端） */
(function () {
  "use strict";

  /* ── i18n：面板独立轻量字典（zh/en，语言跟随主应用/localStorage）── */
  const I18N = {
    zh: {
      assistant: "AI 助理",
      newChat: "新建 Agent（绑定当前选中节点分支；未选中 = 整张脑图）",
      history: "Agent / 历史会话",
      modelSettings: "模型设置",
      modelTitle: "切换模型",
      providerTitle: "Provider",
      noKey: "未配置",
      noKeyTip: "⚠️ {name} 未配置 API Key，请在下方面板粘贴 key",
      configKeyHint: "去模型设置配置 Key",
      background: "背景信息",
      close: "关闭",
      agents: "Agents",
      rootAgent: "整张脑图",
      newAgentBranch: "新建分支 Agent",
      noAgents: "暂无其他 Agent",
      switchAgent: "切换 Agent",
      activeAgent: "当前",
      inputPlaceholder: "输入问题…（Ctrl+J 求助当前节点 / Ctrl+Alt+N 新建会话）",
      send: "发送 ➤",
      abort: "中止 ■",
      bgPlaceholder: "给 AI 的背景信息：这张脑图的主题、项目上下文、你的目标…",
      save: "保存",
      keysHint: "Key 仅保存在本机 private/keys.json，不会上传",
      pasteKey: "粘贴 sk-… 开头的 key",
      nodeAssistFallback: "（引用节点求助）",
      thinking: "思考中…",
      mapUpdated: "🗺️ <em>脑图已更新</em>",
      noHistory: "暂无历史会话",
      noNodeSelected: "请先选中一个节点，再新建分支 Agent",
      nodeAssistNoSelection: "请先在画布中选中一个节点，再点「AI 助理」引用它",
      nMessages: " 条",
      switchingModel: "切换模型…",
      switchFailed: "切换失败",
      thinkingLevel: "思考等级",
      thinkingMax: "最大",
      thinkingLock: "锁定思考等级",
      thinkingLockHint: "锁定后所有新建脑图默认使用当前等级",
      thinkingLocked: "🔒 已锁定 {level}：新建脑图默认用该等级",
      thinkingUnlocked: "🔓 已解锁思考等级",
      agentHandleHint: "双击复制短码 {handle}（click 聚焦该分支节点）",
      agentHandleCopied: "已复制 {tag}（可用来快速引用这个 AI 助理）",
      agentHandlePending: "助理还没就绪，稍后再试",
      menuCopyPath: "复制节点路径",
      menuCopyRef: "复制节点引用（含 uid）",
      menuCopyAgentRef: "复制节点 + 助理引用（含 @短码）",
      menuCopied: "已复制：{text}",
      darkMode: "深色模式",
      darkOn: "🌙 已切换到深色模式",
      darkOff: "☀️ 已切换到浅色模式",
      prefStats: "显示用量条（tokens · 费用 · 上下文）",
      prefHandle: "分支标签显示 @短码",
      prefNodeCopy: "右键菜单提供「复制节点引用」",
      prefStatsHint: "关闭后隐藏面板底部的 token / 费用统计",
      keySavedMask: "已保存 {mask}（留空保存则保持不变）",
      statsTooltip: "当前分支会话：输入（缓存未命中）/ 输出 / 缓存读 · 总计=三者相加（同 DeepSeek 后台的 token 总量）· 费用 · 上下文窗口占用",
      statsTotal: "总计",
      statsMapTooltip: "整张脑图所有分支 AI 助理的累计用量",
      statsMapLabel: "整图",
      statsContext: "上下文",
      statsEmpty: "尚无用量",
      loading: "加载中…",
      loadFailed: "加载失败",
      configured: "已配置 ✓",
      notConfigured: "未配置",
      runtimeError: "AI 运行时异常",
      runtimeErrorHint: "⚠️ AI 运行时不可用：{err}。请查看服务日志：journalctl --user -u comind -n 50",
      clear: "清除",
      showHide: "显示/隐藏",
      keyRequired: "请输入 key",
      saveFailed: "保存失败",
      clearedKey: "已清除 {name} key",
      savedKey: "已保存，服务已重启生效",
      agentStarted: "🔧 分支「{name}」开始工作",
      agentDone: "✅ 分支「{name}」已完成回复",
      busyTitle: "后台 agent 正在工作",
      working: "工作中…",
      rollback: "回滚",
      rollbackHint: "回滚到某一轮对话（撤销该轮之后的对话与脑图改动）",
      rollbackTitle: "回滚到指定轮次",
      rollbackEmpty: "暂无历史轮次",
      rollbackConfirm: "确定回滚到「{msg}」之前？\n将撤销该轮之后的所有对话和脑图改动，那句话会放回输入框。",
      rollbackDone: "撤销成功",
      rollbackSkipped: "{n} 个节点未回滚",
      rollbackFail: "回滚失败：{err}",
      rollbackNoMap: "对话已回滚，脑图未自动恢复",
      compacting: "上下文已满，正在压缩历史…",
      compactDone: "上下文压缩完成，继续对话",
      compactFail: "上下文压缩失败：{err}",
      settings: "设置",
      shortcutSettings: "快捷键",
      shortcutHint: "当前绑定的快捷键一览",
      prefs: "交互偏好",
      followBranch: "切换会话时对焦到绑定分支",
      followBranchHint: "关闭后切会话只切换聊天内容，脑图焦点不动",
      scPrevNextSession: "上一个 / 下一个会话",
      scEscBlur: "输入框取消对焦，回到脑图节点",
      scNewSession: "新建会话",
      scNodeAssist: "当前节点求助",
      deleted: "已删除",
      jumpBottom: "回到底部看最新内容",
      quoteMsg: "引用这条消息（先选中文字则只引用选中部分）",
      quoteFromUser: "引用我的消息",
      quoteFromAssistant: "引用 AI 的回复",
      quoteSelection: "引用选中",
      quotePart: "选中片段",
      quoteChars: "{n} 字",
      quoteOmitted: "已省略中间 {n} 字",
    },
    en: {
      assistant: "AI Assistant",
      newChat: "New Agent (bind to selected node's branch; none = whole map)",
      history: "Agents / History",
      modelSettings: "Model Settings",
      modelTitle: "Switch model",
      providerTitle: "Provider",
      noKey: "no key",
      noKeyTip: "⚠️ {name} has no API key configured, paste one in the panel below",
      configKeyHint: "Go to Model Settings to configure a Key",
      background: "Background",
      close: "Close",
      agents: "Agents",
      rootAgent: "Whole map",
      newAgentBranch: "New branch agent",
      noAgents: "No other agents",
      switchAgent: "Switch agent",
      activeAgent: "Active",
      inputPlaceholder: "Ask a question… (Ctrl+J assist current node / Ctrl+Alt+N new session)",
      send: "Send ➤",
      abort: "Stop ■",
      bgPlaceholder: "Background info for AI: this map's topic, project context, your goals…",
      save: "Save",
      keysHint: "Keys are stored locally in private/keys.json, never uploaded",
      pasteKey: "Paste a key starting with sk-…",
      nodeAssistFallback: "(Assist with node)",
      thinking: "Thinking…",
      mapUpdated: "🗺️ <em>Mind map updated</em>",
      noHistory: "No sessions yet",
      noNodeSelected: "Select a node first to create a branch agent",
      nodeAssistNoSelection: "Select a node on the canvas first, then click AI Assistant to quote it",
      nMessages: " msgs",
      switchingModel: "Switching model…",
      switchFailed: "Switch failed",
      thinkingLevel: "Thinking",
      thinkingMax: "Max",
      thinkingLock: "Lock thinking level",
      thinkingLockHint: "Locked: new mind maps default to the current level",
      thinkingLocked: "🔒 Locked at {level}: new maps default to it",
      thinkingUnlocked: "🔓 Thinking level unlocked",
      agentHandleHint: "Double-click to copy {handle} (single click focuses the branch node)",
      agentHandleCopied: "Copied {tag} — use it to reference this AI assistant",
      agentHandlePending: "Assistant not ready yet, try again in a moment",
      menuCopyPath: "Copy node path",
      menuCopyRef: "Copy node reference (with uid)",
      menuCopyAgentRef: "Copy node + assistant reference (with @handle)",
      menuCopied: "Copied: {text}",
      darkMode: "Dark mode",
      darkOn: "🌙 Dark mode on",
      darkOff: "☀️ Light mode on",
      prefStats: "Show usage bar (tokens · cost · context)",
      prefHandle: "Show @handle on branch label",
      prefNodeCopy: "Right-click menu: copy node reference",
      prefStatsHint: "Hides the token / cost bar at the bottom of the panel",
      keySavedMask: "Saved {mask} (leave blank to keep it)",
      statsTooltip: "This branch: input (cache miss) / output / cache read · total = their sum (same as the token total on the DeepSeek dashboard) · cost · context window usage",
      statsTotal: "total",
      statsMapTooltip: "All AI assistant branches on this mind map, accumulated",
      statsMapLabel: "map",
      statsContext: "ctx",
      statsEmpty: "No usage yet",
      loading: "Loading…",
      loadFailed: "Load failed",
      configured: "Configured ✓",
      notConfigured: "Not configured",
      runtimeError: "AI runtime error",
      runtimeErrorHint: "⚠️ AI runtime unavailable: {err}. Check service logs: journalctl --user -u comind -n 50",
      clear: "Clear",
      showHide: "Show/Hide",
      keyRequired: "Please enter a key",
      saveFailed: "Save failed",
      clearedKey: "Cleared {name} key",
      savedKey: "Saved, service restarted",
      agentStarted: "🔧 Branch \"{name}\" started working",
      agentDone: "✅ Branch \"{name}\" finished",
      busyTitle: "Background agents working",
      working: "Working…",
      rollback: "Rollback",
      rollbackHint: "Roll back to a previous turn (undo conversation & map changes after it)",
      rollbackTitle: "Roll back to a turn",
      rollbackEmpty: "No turns yet",
      rollbackConfirm: "Roll back to before \"{msg}\"?\nAll conversation and map changes after this turn will be undone, and the message goes back to the input box.",
      rollbackDone: "Rolled back",
      rollbackSkipped: "{n} node(s) not rolled back",
      rollbackFail: "Rollback failed: {err}",
      rollbackNoMap: "Conversation rolled back, map not restored",
      compacting: "Context is full, compacting history…",
      compactDone: "Context compacted, continue chatting",
      compactFail: "Context compaction failed: {err}",
      settings: "Settings",
      shortcutSettings: "Shortcuts",
      shortcutHint: "Currently bound shortcuts",
      prefs: "Preferences",
      followBranch: "Focus bound branch when switching sessions",
      followBranchHint: "When off, switching sessions only switches chat content",
      scPrevNextSession: "Previous / next session",
      scEscBlur: "Blur input, focus back to map node",
      scNewSession: "New session",
      scNodeAssist: "Assist with current node",
      deleted: "Deleted",
      jumpBottom: "Jump to latest",
      quoteMsg: "Quote this message (or select text to quote only that)",
      quoteFromUser: "Quoted your message",
      quoteFromAssistant: "Quoted AI reply",
      quoteSelection: "Quote selection",
      quotePart: "selection",
      quoteChars: "{n} chars",
      quoteOmitted: "{n} chars omitted in middle",
    },
  };
  let _lang = null;
  function detectLang() {
    try {
      // localStorage 是全局语言偏好的唯一来源（getLanguage/saveLanguage 都走这里）
      const s = localStorage.getItem("SIMPLE_MIND_MAP_LANG");
      if (s) return s;
      if (window.takeOverAppMethods && window.takeOverAppMethods.getLanguage) {
        const l = window.takeOverAppMethods.getLanguage();
        if (l) return l;
      }
    } catch (_) {}
    return "zh"; // 默认中文
  }
  // 将前端语言 key（zh/zhtw/en/vi）映射到 I18N 字典 key
  // zhtw/vi 等没有独立翻译的变体 fallback 到最接近的基础语言
  function resolveI18nKey(raw) {
    if (I18N[raw]) return raw;
    // zh 变体（zhtw 等）→ zh
    if (raw.startsWith("zh")) return "zh";
    // 其他未知语言 → en
    return "en";
  }
  function lang() {
    if (!_lang) _lang = detectLang();
    return _lang;
  }
  function t(key, vars) {
    const resolved = resolveI18nKey(lang());
    const d = I18N[resolved] || I18N.zh;
    let s = d[key] !== undefined ? d[key] : (I18N.zh[key] !== undefined ? I18N.zh[key] : key);
    if (vars) {
      Object.keys(vars).forEach((k) => { s = s.replace("{" + k + "}", vars[k]); });
    }
    return s;
  }

  let _es = null;            // EventSource
  let _streaming = false;
  let _currentBubble = null;
  let _streamRaw = "";
  let _deltaRaf = 0;
  let _mindMap = null;
  let _currentBranch = "";   // "" = root agent（整张脑图）；非空 = 绑定分支 uid
  let _agents = [];          // 该脑图的所有 agent 列表（root + 各分支）
  let _pendingBranchLabel = "";  // 新建分支 agent 时的节点文本（agents 刷新前临时显示）
  let _currentSessionFile = "";  // 当前正在查看的 session 文件（前端维护，历史列表高亮用）
  let _sessionPage = 0;          // 历史列表当前页（从 0 开始）
  const _sessionPageSize = 20;   // 历史列表每页 session 数（防卡顿：session 多时不整页渲染）
  let _pollTimer = null;         // 后台 agent 状态轮询（面板打开期间每 3s）
  let _agentsSnapshot = {};      // 上次轮询的 branch_uid → streaming，用于检测开始/完成
  let _viewEpoch = 0;            // 单调视图代次：切会话/分支/关面板时递增，丢弃过期响应
  let _sending = false;          // 发送进行中守卫：防连按双发及被 status 轮询误清气泡
  let _domAbort = null;          // createDOM() 绑定的全局监听控制器（rebuildForLang 时销毁）
  let _labelClickTimer = null;   // 区分分支标签单击聚焦与双击复制 @handle

  /* ── 消息区滚动策略：贴底才自动跟随，用户往上翻阅历史时绝不打断 ──
     以前的实现每来一个流式 delta / 每条新气泡都无条件 scrollTop=scrollHeight，
     SSE 重连（recoverStreamState → loadHistory(true)）还会整块重建消息区，
     结果用户翻历史时被反复拽回最底部。现在统一走 stickBottom 判定。 */
  const STICK_THRESHOLD = 80;    // px：离底部多近算"贴底"
  let _stickBottom = true;       // 当前是否贴底跟随（随 scroll 事件更新）
  function isNearBottom(box) {
    if (!box) return true;
    return box.scrollHeight - box.scrollTop - box.clientHeight <= STICK_THRESHOLD;
  }
  // 自动跟随：只有贴底时才滚到底，否则保持用户当前位置
  function autoScroll(box) {
    if (!box) box = document.getElementById("ai-messages");
    if (!box) return;
    if (_stickBottom) box.scrollTop = box.scrollHeight;
  }
  // "回到底部"浮标：非贴底时显示，有新内容提示用户
  function updateJumpBtn(autoShow) {
    const btn = document.getElementById("ai-jump-bottom");
    if (!btn) return;
    const box = document.getElementById("ai-messages");
    const show = box && !isNearBottom(box);
    btn.classList.toggle("hidden", !show);
    if (!show) btn.classList.remove("bump");
    else if (autoShow) btn.classList.add("bump");
  }
  // 清空消息区（切 session / 新建 / 回滚）：重置签名与贴底状态，
  // 否则切到新会话后 _stickBottom 还残留上一个会话的"翻历史中"状态
  function clearMessages() {
    const box = document.getElementById("ai-messages");
    if (!box) return;
    box.innerHTML = "";
    box.dataset.histSig = "";
    _stickBottom = true;
    updateJumpBtn(false);
    clearQuote();   // 引用属于上一轮上下文，切会话后不残留
  }

  /* ── 消息引用（微信式）：引用某条历史消息再追问，AI 能对应上"上面那条" ──
     前端格式进 prompt 后在消息开头拼一段 [QUOTE role=assistant]...[/QUOTE]，
     后端透传给 agent；历史重读时 renderUserMsg 再把它渲染成引用块。 */
  const QUOTE_MAX = 4000;      // 引用正文上限（超出则保留头尾、略去中间，避免上下文膨胀）
  const QUOTE_HEAD_RATIO = 0.7;
  let _pendingQuote = null;   // {role, text, len, cut, sel} 待发送的引用
  // 长文本智能截断：只截开头会把结论（通常在末尾）删掉，所以保留头 70% + 尾 30%
  function truncateQuote(text) {
    const s = (text || "").trim();
    if (s.length <= QUOTE_MAX) return { text: s, cut: 0 };
    const head = Math.floor(QUOTE_MAX * QUOTE_HEAD_RATIO);
    const tail = QUOTE_MAX - head;
    const omitted = s.length - QUOTE_MAX;
    return { text: s.slice(0, head) + "\n…（此处略去 " + omitted + " 字）…\n" + s.slice(-tail), cut: omitted };
  }
  function msgQuoteHtml(role, text) {
    const label = role === "user" ? t("quoteFromUser") : t("quoteFromAssistant");
    return '<div class="ai-msg-quote"><div class="ai-msg-quote-label">❝ ' + esc(label) +
      '</div><div class="ai-msg-quote-text">' + esc(text || "") + "</div></div>";
  }
  // 把 DOM 节点往上找所属气泡（选区的锚点/焦点用它定位）
  function bubbleOf(node) {
    let el = node && (node.nodeType === 1 ? node : node.parentNode);
    while (el && el !== document.body) {
      if (el.classList && el.classList.contains("ai-bubble")) return el;
      el = el.parentNode;
    }
    return null;
  }
  // 当前选区若落在同一气泡内，返回 {role, text, bubble}；否则 null
  function selectionInBubble() {
    try {
      const sel = window.getSelection();
      if (!sel || sel.isCollapsed) return null;
      const text = sel.toString().trim();
      if (!text) return null;
      const a = bubbleOf(sel.anchorNode), b = bubbleOf(sel.focusNode);
      if (!a || a !== b) return null;
      return { role: a.classList.contains("user") ? "user" : "assistant", text, bubble: a };
    } catch (_) { return null; }
  }
  function bubblePlainText(div) {
    if (!div) return "";
    const raw = div.dataset.rawText;
    if (raw) return raw.trim();
    // 兼底：拷一份去掉引用按钮后取纯文本（用户气泡没存 raw）
    const clone = div.cloneNode(true);
    clone.querySelectorAll(".ai-quote-btn").forEach((n) => n.remove());
    return (clone.innerText || clone.textContent || "").trim();
  }
  function setQuote(role, text, meta) {
    const s = (text || "").trim();
    if (!s) return;
    const r = truncateQuote(s);
    _pendingQuote = {
      role: role === "user" ? "user" : "assistant",
      text: r.text,
      len: s.length,
      cut: r.cut,
      sel: !!(meta && meta.sel),
    };
    renderQuotePreview();
    hideSelBtn();
    const inp = document.getElementById("ai-input");
    if (inp) inp.focus();
  }
  function clearQuote() {
    if (!_pendingQuote) return;
    _pendingQuote = null;
    renderQuotePreview();
  }
  function renderQuotePreview() {
    const bar = document.getElementById("ai-quote-preview");
    if (!bar) return;
    if (!_pendingQuote) { bar.classList.add("hidden"); return; }
    const q = _pendingQuote;
    const base = q.role === "user" ? t("quoteFromUser") : t("quoteFromAssistant");
    const bits = [base + (q.sel ? "（" + t("quotePart") + "）" : ""), t("quoteChars", { n: q.len })];
    if (q.cut) bits.push(t("quoteOmitted", { n: q.cut }));
    bar.querySelector(".ai-quote-preview-label").textContent = bits.join(" · ");
    bar.querySelector(".ai-quote-preview-text").textContent = q.text;
    bar.classList.remove("hidden");
  }
  /* ── 选中文字后的浮动「❝ 引用选中」按钮（只引一两句时用）── */
  let _selBtn = null;
  function hideSelBtn() {
    if (_selBtn) { _selBtn.remove(); _selBtn = null; }
  }
  function showSelBtn() {
    hideSelBtn();
    const p = selectionInBubble();
    if (!p) return;
    let rect = null;
    try { rect = window.getSelection().getRangeAt(0).getBoundingClientRect(); } catch (_) { return; }
    if (!rect || (!rect.width && !rect.height)) return;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "ai-quote-fly";
    btn.textContent = "❝ " + t("quoteSelection");
    btn.title = t("quoteMsg");
    // preventDefault 保住选区，不然 mousedown 一瞬就把选区收起来了
    btn.addEventListener("mousedown", (ev) => ev.preventDefault());
    btn.addEventListener("click", (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      setQuote(p.role, p.text, { sel: true });
      try { window.getSelection().removeAllRanges(); } catch (_) {}
    });
    document.body.appendChild(btn);
    const w = btn.offsetWidth || 92, h = btn.offsetHeight || 26;
    let left = rect.left + rect.width / 2 - w / 2;
    let top = rect.top - h - 6;
    if (top < 6) top = rect.bottom + 6;
    left = Math.max(6, Math.min(left, window.innerWidth - w - 6));
    btn.style.left = Math.round(left) + "px";
    btn.style.top = Math.round(top) + "px";
    _selBtn = btn;
  }
  function bindScrollStick() {
    const box = document.getElementById("ai-messages");
    if (!box || box.dataset.stickBound) return;
    box.dataset.stickBound = "1";
    box.addEventListener("scroll", () => {
      _stickBottom = isNearBottom(box);
      updateJumpBtn(false);
    }, { passive: true });
    const btn = document.getElementById("ai-jump-bottom");
    if (btn) btn.addEventListener("click", () => {
      _stickBottom = true;
      box.scrollTop = box.scrollHeight;
      btn.classList.remove("bump");
      updateJumpBtn(false);
    });
    // 选中文字 → 浮出「引用选中」按钮；点空白/滚动/再选就收起来
    box.addEventListener("mouseup", (ev) => {
      // 点引用按钮本身时不要又弹浮标（它自己会处理）
      if (ev.target && ev.target.closest && ev.target.closest(".ai-quote-btn")) return;
      setTimeout(showSelBtn, 10);
    });
    box.addEventListener("mousedown", hideSelBtn);
    box.addEventListener("scroll", hideSelBtn, { passive: true });
    const docSig = _domAbort ? _domAbort.signal : undefined;
    // 点面板外/其他位置也收起浮标（选区已失效）
    document.addEventListener("mousedown", (ev) => {
      if (_selBtn && ev.target !== _selBtn) hideSelBtn();
    }, docSig ? { capture: true, signal: docSig } : true);
    document.addEventListener("selectionchange", () => {
      const sel = window.getSelection();
      if (!sel || sel.isCollapsed) hideSelBtn();
    }, docSig ? { signal: docSig } : false);
  }

  /* ── 已读标记：localStorage 记每个 session 最后查看时间，历史列表据此显示未读红点 ── */
  function readTs(file) {
    try {
      const v = localStorage.getItem("comind_read_ts:" + mapKey() + ":" + file);
      return v ? parseFloat(v) : 0;
    } catch (_) { return 0; }
  }
  function markRead(file) {
    if (!file) return;
    try { localStorage.setItem("comind_read_ts:" + mapKey() + ":" + file, String(Date.now() / 1000)); } catch (_) {}
  }
  /* ── 上次查看的 session：进入页面打开面板时恢复，而不是固定回 root ── */
  function lastViewKey() { return "comind_last_view:" + mapKey(); }
  function readLastView() {
    try { return JSON.parse(localStorage.getItem(lastViewKey()) || "null"); } catch (_) { return null; }
  }
  function recordLastView(file, branch) {
    // 允许 file 为空但 branch 非空：新分支还没发消息时没有 session 文件，
    // 也要记住「停在这个分支」，否则关面板重开会丢新分支、恢复旧 session
    if (!file && !branch) return;
    try {
      const cur = readLastView();
      if (cur && cur.file === (file || "") && (cur.branch || "") === (branch || "")) return;
      localStorage.setItem(lastViewKey(), JSON.stringify({ file: file || "", branch: branch || "", ts: Date.now() }));
    } catch (_) {}
  }

  function mapKey() { return window.currentFileName || ""; }
  function api(suffix, branch) {
    const b = branch !== undefined ? branch : _currentBranch;
    let url = "/api/chat/" + encodeURIComponent(mapKey()) + "/" + suffix;
    if (b) url += (url.indexOf("?") >= 0 ? "&" : "?") + "branch=" + encodeURIComponent(b);
    return url;
  }
  // 给 api() URL 追加 query 参数。api() 可能已带 ?branch=xxx（_currentBranch 非空），
  // 再拼 "?xx" 会变双问号 → 后端解析丢参数（如 limit 丢失返回纯 list，res.items 为空
  // → 快捷键/恢复/分页静默失效）。统一走这里按已有 query 决定 & 或 ?。
  function apiQuery(suffix, params) {
    const base = api(suffix);
    const qs = Object.keys(params || {})
      .map((k) => encodeURIComponent(k) + "=" + encodeURIComponent(params[k]))
      .join("&");
    return qs ? base + (base.indexOf("?") >= 0 ? "&" : "?") + qs : base;
  }
  const _ESC_MAP = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => _ESC_MAP[c]);
  }

  /* ── DOM ── */
  function createDOM() {
    if (_domAbort) {
      try { _domAbort.abort(); } catch (_) {}
    }
    _domAbort = typeof AbortController !== "undefined" ? new AbortController() : null;

    if (!document.querySelector('link[href*="/ai-assistant/ai-assistant.css"]')) {
      const link = document.createElement("link");
      link.rel = "stylesheet";
      link.href = "/ai-assistant/ai-assistant.css?v=" + Date.now();
      document.head.appendChild(link);
    }

    const fab = document.createElement("button");
    fab.id = "ai-fab"; fab.className = "ai-fab"; fab.title = t("assistant");
    fab.textContent = "🤖";
    document.body.appendChild(fab);

    const panel = document.createElement("div");
    panel.id = "ai-panel"; panel.className = "ai-panel hidden";
    panel.innerHTML = `
      <div class="ai-header" id="ai-header">
        <span class="ai-title" id="ai-title">🤖 ${t("assistant")}</span>
        <div class="ai-label-group">
          <span class="ai-agent-label" id="ai-agent-label" title="${t("switchAgent")}"></span>
          <span class="ai-busy hidden" id="ai-busy" title="${t("busyTitle")}"></span>
        </div>
        <span class="ai-status" id="ai-status"></span>
        <span class="ai-flex"></span>
        <button class="ai-btn-sm" id="ai-new" title="${t("newChat")}">＋</button>
        <button class="ai-btn-sm" id="ai-rollback" title="${t("rollbackHint")}">↩</button>
        <button class="ai-btn-sm" id="ai-hist" title="${t("history")}">📂</button>
        <button class="ai-btn-sm" id="ai-close" title="${t("close")}">✕</button>
      </div>
      <div class="ai-body">
        <div class="ai-session-list hidden" id="ai-session-list"></div>
        <div class="ai-session-list hidden" id="ai-rollback-list"></div>
        <div class="ai-messages" id="ai-messages" data-empty="${t("noHistory")}"></div>
        <button class="ai-jump-bottom hidden" id="ai-jump-bottom" title="${t("jumpBottom")}">↓</button>
        <div class="ai-bg-drawer hidden" id="ai-bg-drawer">
          <textarea id="ai-bg-text" placeholder="${t("bgPlaceholder")}"></textarea>
          <div class="bar">
            <button class="ai-bg-close" id="ai-bg-close">${t("close")}</button>
            <button class="ai-bg-save" id="ai-bg-save">${t("save")}</button>
          </div>
        </div>
        <div class="ai-settings-drawer hidden" id="ai-settings-drawer">
          <div class="ai-settings-scroll" id="ai-settings-scroll">
            <details class="ai-settings-group">
              <summary>⚙️ ${t("modelSettings")}</summary>
              <div class="ai-settings-body">
                <div class="ai-keys-hint">${t("keysHint")}</div>
                <div class="ai-keys-list" id="ai-keys-list"></div>
              </div>
            </details>
            <details class="ai-settings-group">
              <summary>⌨️ ${t("shortcutSettings")}</summary>
              <div class="ai-settings-body">
                <div class="ai-keys-hint">${t("shortcutHint")}</div>
                <div class="ai-shortcut-row"><span class="ai-shortcut-keys">Ctrl+Alt+PageUp / PageDown</span><span class="ai-shortcut-desc">${t("scPrevNextSession")}</span></div>
                <div class="ai-shortcut-row"><span class="ai-shortcut-keys">Esc</span><span class="ai-shortcut-desc">${t("scEscBlur")}</span></div>
                <div class="ai-shortcut-row"><span class="ai-shortcut-keys">Ctrl+Alt+N</span><span class="ai-shortcut-desc">${t("scNewSession")}</span></div>
                <div class="ai-shortcut-row"><span class="ai-shortcut-keys">Ctrl+J</span><span class="ai-shortcut-desc">${t("scNodeAssist")}</span></div>
              </div>
            </details>
            <details class="ai-settings-group">
              <summary>🎯 ${t("prefs")}</summary>
              <div class="ai-settings-body">
                <label class="ai-pref-row"><input type="checkbox" id="ai-pref-follow"> <span>${t("followBranch")}</span></label>
                <div class="ai-pref-hint">${t("followBranchHint")}</div>
                <label class="ai-pref-row"><input type="checkbox" id="ai-pref-stats"> <span>${t("prefStats")}</span></label>
                <label class="ai-pref-row"><input type="checkbox" id="ai-pref-handle"> <span>${t("prefHandle")}</span></label>
                <label class="ai-pref-row"><input type="checkbox" id="ai-pref-nodecopy"> <span>${t("prefNodeCopy")}</span></label>
                <div class="ai-pref-hint">${t("prefStatsHint")}</div>
              </div>
            </details>
          </div>
          <div class="bar">
            <button class="ai-bg-close" id="ai-settings-close">${t("close")}</button>
          </div>
        </div>
      </div>
      <div class="ai-toolbar">
        <select class="ai-provider-select" id="ai-provider" title="${t("providerTitle")}"></select>
        <select class="ai-model-select" id="ai-model" title="${t("modelTitle")}"></select>
        <select class="ai-thinking-select" id="ai-thinking" title="${t("thinkingLevel")}"></select>
        <button class="ai-tool-btn ai-lock-btn" id="ai-thinking-lock" title="${t("thinkingLockHint")}">🔓</button>
        <button class="ai-tool-btn" id="ai-bg" title="${t("background")}">📝 <span>${t("background")}</span></button>
        <button class="ai-tool-btn" id="ai-dark" title="${t("darkMode")}">🌙</button>
        <button class="ai-tool-btn" id="ai-settings" title="${t("settings")}">⚙️ <span>${t("settings")}</span></button>
      </div>
      <div class="ai-stats-bar">
        <span class="ai-stats hidden" id="ai-stats" title="${t("statsTooltip")}"></span>
        <span class="ai-stats-total hidden" id="ai-stats-total" title="${t("statsMapTooltip")}"></span>
      </div>
      <div class="ai-input-area">
        <div class="ai-quote-preview hidden" id="ai-quote-preview">
          <div class="ai-quote-preview-body">
            <div class="ai-quote-preview-label"></div>
            <div class="ai-quote-preview-text"></div>
          </div>
          <button class="ai-quote-preview-x" id="ai-quote-preview-x" title="${t("close")}">✕</button>
        </div>
        <div class="ai-input-wrap">
          <div class="ai-input" id="ai-input" contenteditable="true"
               data-placeholder="${t("inputPlaceholder")}"></div>
        </div>
        <div class="ai-input-buttons">
          <button class="ai-send" id="ai-send">${t("send")}</button>
          <button class="ai-abort hidden" id="ai-abort">${t("abort")}</button>
        </div>
      </div>
      <div class="ai-resize" id="ai-resize" title="拖拽调整大小"></div>`;
    document.body.appendChild(panel);
    bindScrollStick();

    fab.addEventListener("click", togglePanel);
    document.getElementById("ai-close").addEventListener("click", togglePanel);
    document.getElementById("ai-send").addEventListener("click", sendMessage);
    document.getElementById("ai-quote-preview-x").addEventListener("click", clearQuote);
    document.getElementById("ai-abort").addEventListener("click", abortChat);
    document.getElementById("ai-new").addEventListener("click", newAgent);
    document.getElementById("ai-rollback").addEventListener("click", toggleRollbackList);
    document.getElementById("ai-hist").addEventListener("click", toggleSessions);
    document.getElementById("ai-bg").addEventListener("click", openBg);
    document.getElementById("ai-dark").addEventListener("click", toggleDarkMode);
    // 交互偏好开关
    const bindPref = (id, name) => {
      const el = document.getElementById(id);
      if (!el) return;
      el.addEventListener("change", () => prefSet(name, el.checked));
    };
    bindPref("ai-pref-stats", "stats");
    bindPref("ai-pref-handle", "handle");
    bindPref("ai-pref-nodecopy", "nodecopy");
    document.getElementById("ai-bg-close").addEventListener("click", closeBg);
    document.getElementById("ai-bg-save").addEventListener("click", saveBg);
    document.getElementById("ai-settings").addEventListener("click", openSettings);
    document.getElementById("ai-settings-close").addEventListener("click", closeSettings);
    document.getElementById("ai-keys-list").addEventListener("click", onKeysListClick);
    document.getElementById("ai-pref-follow").addEventListener("change", (e) => {
      savePrefFollowBranch(e.target.checked);
    });
    // 折叠组展开状态变化 → 记忆，重开面板保持（toggle 不冒泡，必须 capture）
    document.getElementById("ai-settings-drawer").addEventListener("toggle", (e) => {
      if (e.target && e.target.tagName === "DETAILS") saveSettingsGroupStates();
    }, true);
    document.getElementById("ai-provider").addEventListener("change", onProviderChange);
    document.getElementById("ai-model").addEventListener("change", onModelChange);
    document.getElementById("ai-thinking").addEventListener("change", onThinkingChange);
    document.getElementById("ai-thinking-lock").addEventListener("click", onThinkingLockClick);
    // 点击左上角分支标签 → 延迟聚焦，避免双击复制 @handle 时先触发两次聚焦平移
    document.getElementById("ai-agent-label").addEventListener("click", () => {
      if (_labelClickTimer) clearTimeout(_labelClickTimer);
      _labelClickTimer = setTimeout(() => {
        _labelClickTimer = null;
        focusBranchNode();
      }, 220);
    });
    // 双击（不聚焦节点，只复制短码）：习惯单击聚焦、双击复制互不干扰
    document.getElementById("ai-agent-label").addEventListener("dblclick", (e) => {
      if (_labelClickTimer) { clearTimeout(_labelClickTimer); _labelClickTimer = null; }
      copyAgentHandle(e);
    });

    const input = document.getElementById("ai-input");
    input.addEventListener("keydown", onInputKeydown);
    // 粘贴/拖入一律拍平成纯文本，否则输入框里是原格式（字体/颜色/列表），
    // 发出去却只剩 textContent —— 两边割裂
    input.addEventListener("paste", onInputPaste);
    input.addEventListener("drop", onInputDrop);
    // 历史消息里的引用 chip 是 innerHTML 插入的，用事件委托支持点击定位
    document.getElementById("ai-messages").addEventListener("click", (e) => {
      const chip = e.target.closest(".ai-quote-chip");
      if (chip && chip.dataset.uid) focusNode(chip.dataset.uid);
    });
    initDrag(panel, document.getElementById("ai-header"));
    initResize(panel);
  }

  /* ── 拖拽：header 拖动面板位置（PC/移动端统一逻辑，无移动端分支）── */
  function initDrag(panel, handle) {
    let dragging = false, sx, sy, sl, st;
    const docOpts = _domAbort ? { signal: _domAbort.signal } : false;
    handle.style.cursor = "grab";
    handle.addEventListener("mousedown", (e) => {
      if (e.target.closest("button,select") || e.target.closest("#ai-agent-label")) return; // 不在按钮/下拉/分支标签上拖拽
      dragging = true;
      const r = panel.getBoundingClientRect();
      sx = e.clientX; sy = e.clientY; sl = r.left; st = r.top;
      e.preventDefault();
    });
    document.addEventListener("mousemove", (e) => {
      if (!dragging) return;
      // 边界限制：面板至少留 80px 在视口内，防止拖出屏幕找不回来
      const maxLeft = window.innerWidth - 80;
      const maxTop = window.innerHeight - 80;
      panel.style.left = Math.min(Math.max(0, sl + e.clientX - sx), maxLeft) + "px";
      panel.style.top = Math.min(Math.max(0, st + e.clientY - sy), maxTop) + "px";
      panel.style.right = "auto"; panel.style.bottom = "auto";
    }, docOpts);
    document.addEventListener("mouseup", () => { dragging = false; }, docOpts);
  }

  /* ── 拖拽调整大小：右下角 handle，尺寸记忆 localStorage（PC/移动端统一逻辑）── */
  function initResize(panel) {
    // 恢复上次调整的尺寸
    try {
      const s = JSON.parse(localStorage.getItem("comind_panel_size") || "null");
      if (s && s.w >= 340 && s.h >= 380) {
        panel.style.width = s.w + "px";
        panel.style.height = s.h + "px";
      }
    } catch (_) {}
    const handle = document.getElementById("ai-resize");
    if (!handle) return;
    let resizing = false, sx, sy, sw, sh;
    const docOpts = _domAbort ? { signal: _domAbort.signal } : false;
    handle.addEventListener("mousedown", (e) => {
      resizing = true;
      const r = panel.getBoundingClientRect();
      sx = e.clientX; sy = e.clientY; sw = r.width; sh = r.height;
      e.preventDefault(); e.stopPropagation();
    });
    document.addEventListener("mousemove", (e) => {
      if (!resizing) return;
      const w = Math.min(Math.max(sw + e.clientX - sx, 340), window.innerWidth - 16);
      const h = Math.min(Math.max(sh + e.clientY - sy, 380), window.innerHeight - 100);
      panel.style.width = w + "px";
      panel.style.height = h + "px";
    }, docOpts);
    document.addEventListener("mouseup", () => {
      if (!resizing) return;
      resizing = false;
      try {
        localStorage.setItem("comind_panel_size",
          JSON.stringify({ w: panel.offsetWidth, h: panel.offsetHeight }));
      } catch (_) {}
    }, docOpts);
  }

  function togglePanel() {
    const panel = document.getElementById("ai-panel");
    const fab = document.getElementById("ai-fab");
    const nowHidden = panel.classList.toggle("hidden");
    fab.classList.toggle("active", !nowHidden);
    // 面板开关状态存服务端，不依赖浏览器缓存
    fetch(api("panel"), {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ open: !nowHidden }),
    }).catch(() => {});
    if (!nowHidden) {
      const ep = ++_viewEpoch;
      // 恢复上次查看的 session（刷新后不固定回 root）；无记录/记录失效则默认流程
      const rec = readLastView();
      if (rec && rec.file) {
        fetch(apiQuery("all_sessions", { limit: 0 })).then((r) => r.json()).then((res) => {
          if (ep !== _viewEpoch || panel.classList.contains("hidden")) return;
          const items = res.items || [];
          if (items.some((it) => it.file === rec.file)) {
            switchSession(rec.file, rec.branch || "");
            loadModels(); startPolling();
          } else { openPanelRoutine(); }
        }).catch(() => {
          if (ep === _viewEpoch && !panel.classList.contains("hidden")) openPanelRoutine();
        });
      } else if (rec && rec.branch) {
        // 新分支还没发消息（无 session 文件）——恢复到该分支而不是旧 session
        restoreBranch(rec.branch);
        loadModels(); startPolling();
      } else { openPanelRoutine(); }
    } else {
      _viewEpoch++;
      disconnectSSE();
      stopPolling();
    }
  }
  function openPanelRoutine() {
    loadHistory();
    if (!connectSSE()) recoverStreamState();
    loadModels();
    refreshAgents();
    startPolling();
  }
  // 恢复到「已绑定但还没发消息的分支」（无 session 文件）：
  // 清空消息区、挂到该分支的 SSE、等用户发消息时自然创建 session。
  // 区别于 switchSession——那里要求 session 文件已存在。
  function restoreBranch(branch) {
    _viewEpoch++;
    _currentBranch = branch || "";
    _currentSessionFile = "";
    setStreaming(false);
    disconnectSSE();
    loadSessionStats();   // 切分支必须重算：用量条是 per-branch 的，不刷会显示上个分支的数字
    clearMessages();
    const slist = document.getElementById("ai-session-list");
    if (slist) slist.classList.add("hidden");
    const rlist = document.getElementById("ai-rollback-list");
    if (rlist) rlist.classList.add("hidden");
    loadAgentLabel();
    refreshAgents();
    if (!connectSSE()) recoverStreamState();
  }
  function openPanelFlash() {
    const panel = document.getElementById("ai-panel");
    if (panel.classList.contains("hidden")) togglePanel();
    const header = document.getElementById("ai-header");
    header.classList.remove("flash");
    void header.offsetWidth;
    header.classList.add("flash");
  }
  /* ── SSE ── */
  function connectSSE() {
    // 幂等：已存在且连接打开（OPEN=1）时不重建；CONNECTING(0)/CLOSED(2) 说明
    // EventSource 对象还在但连接已断（浏览器自动重连中/失败）→ 必须重建，
    // 否则 prompt 发出去了 SSE 收不到，消息静默丢失（真机移动端"断联要刷新"根因）
    if (_es && _es.readyState === 1) return false;
    if (_es) { try { _es.close(); } catch (_) {} _es = null; }
    _es = new EventSource(api("events"));
    _es.addEventListener("agent_start", () => setStreaming(true));
    _es.addEventListener("agent_end", (e) => {
      try {
        const ev = JSON.parse(e.data || "{}");
        const msgs = ev.messages || [];
        const last = msgs[msgs.length - 1] || {};
        if (last.errorMessage) addBubble("assistant", "[Error] " + esc(last.errorMessage));
      } catch (_) {}
      setStreaming(false);
      finalizeLastBubble();
      loadSessionStats();
    });
    // 上下文压缩（pi 上下文满时自动触发）：给用户可见反馈，
    // 否则压缩会默默占用 5~15s，用户只感觉"这轮怎么这么慢"
    _es.addEventListener("compaction_start", () => {
      const box = document.getElementById("ai-messages");
      if (!box) return;
      const div = document.createElement("div");
      div.className = "ai-compacting";
      div.textContent = "⏳ " + t("compacting");
      box.appendChild(div);
      autoScroll(box);
    });
    _es.addEventListener("compaction_end", (e) => {
      const box = document.getElementById("ai-messages");
      if (!box) return;
      const el = box.querySelector(".ai-compacting");
      if (!el) return;
      try {
        const ev = JSON.parse(e.data);
        if (ev.errorMessage) {
          el.textContent = "⚠️ " + t("compactFail", { err: ev.errorMessage });
          el.classList.add("fail");
          setTimeout(() => el.remove(), 6000);
          return;
        }
      } catch (_) {}
      el.textContent = "✅ " + t("compactDone");
      el.classList.add("done");
      setTimeout(() => el.remove(), 4000);
    });
    _es.addEventListener("runtime_error", (e) => {
      try {
        const ev = JSON.parse(e.data || "{}");
        if (ev.source === "pi" && ev.message) addBubble("assistant", "[Pi] " + esc(ev.message));
      } catch (_) {}
    });
    // On SSE reconnect (browser auto-reconnects), recover state
    _es.addEventListener("open", () => recoverStreamState());
    _es.addEventListener("message_update", (e) => {
      if (!_streaming) return; // abort 后丢弃残留内容事件
      try {
        const ev = JSON.parse(e.data);
        const d = ev.assistantMessageEvent || {};
        if (d.type === "text_delta") appendDelta(d.delta);
        else if (d.type === "thinking_start") showThinking();
        else if (d.type === "thinking_delta") appendThinking(d.delta);
        else if (d.type === "thinking_end") hideThinking();
      } catch (_) {}
    });
    _es.addEventListener("tool_execution_start", (e) => {
      if (!_streaming) return; // abort 后丢弃
      try {
        const ev = JSON.parse(e.data);
        appendToolCall(ev.toolName, ev.args);
      } catch (_) {}
    });
    _es.addEventListener("mindmap_update", (e) => {
      try {
        const ev = JSON.parse(e.data);
        // ⚠️ 后端 events() 对每次连接都 subscribe(replay=True)，会重放
        // last_map_event（最近一次 AI 改图广播）。刷新场景画布已从磁盘加载
        // 最新数据（版本=注入的 __comindMapVer），重放广播版本 <= 画布版本
        // → 数据已最新，跳过（不再重复弹 "+N -M" 动画）；只有真落后
        // （SSE 断线窗口期错过的广播，ver 更大）才需要应用。
        const localVer = window.__comindMapVer || 0;
        if (typeof ev.ver === "number" && ev.ver <= localVer) return;
        // 气泡只在「写者分支 == 当前选中分支」时弹进本会话消息流；后台
        // 其他分支的改图只同步画布 + 播 +N -M 动画，不往当前会话插气泡
        // （ev.branch 是后端广播的写者分支；undefined = 旧版后端，按自己的处理）
        const mine = ev.branch === undefined || (ev.branch || "") === (_currentBranch || "");
        applyMapUpdate(ev.tree, ev.stats, !mine);
        // 对齐画布写版本：保存时后端据此判断前端是否落后（防旧画布覆盖 AI 改动）
        if (typeof ev.ver === "number") window.__comindMapVer = ev.ver;
      } catch (_) {}
    });
    return true;
  }
  function disconnectSSE() { if (_es) { _es.close(); _es = null; } }

  /* ── 状态恢复：页面刷新/SSE 重连/切换 session 后，与后端 streaming 状态双向对齐 ── */
  function recoverStreamState() {
    const ep = _viewEpoch;
    fetch(api("status")).then(function(r) { return r.json(); }).then(function(d) {
      if (ep !== _viewEpoch || _sending) return;
      // 双向同步：后端 streaming=false 时也要清掉残留的"思考中/中止"UI
      // （例如旧 session 在思考、切到空闲的新 session——不主动清就会残留）
      setStreaming(!!d.streaming);
      // 后端空闲时强制刷新消息区：SSE 断线重连窗口（移动端浏览器掐线）内
      // agent 可能已跑完、_buffer 被 agent_end 清空，重放补不到 → 直接拉磁盘历史
      if (!d.streaming) loadHistory(true);
    }).catch(function() {});
    // 画布版本对齐兜底：多 session 并发时，SSE 重连窗口期的 mindmap_update
    // 可能丢失（后端已缓存 last_map_event 重放兜底，但后端 session 被
    // MAX_SESSIONS 淘汰重建时缓存也没了）。这里对比版本，落后则主动拉最新树。
    try {
      fetch("/api/ver?name=" + encodeURIComponent(mapKey()))
        .then(function(r) { return r.json(); })
        .then(function(d) {
          if (ep !== _viewEpoch) return;
          const serverVer = (d && d.version) || 0;
          const localVer = window.__comindMapVer || 0;
          if (serverVer <= localVer || !_mindMap) return;
          fetch("/api/load?name=" + encodeURIComponent(mapKey()))
            .then(function(r) { return r.json(); })
            .then(function(data) {
              if (ep !== _viewEpoch) return;
              const md = (data && data.mindMapData) || data || {};
              const root = md.root || null;
              if (root) {
                applyMapUpdateSilent(root);
                window.__comindMapVer = serverVer;
              }
            }).catch(function() {});
        }).catch(function() {});
    } catch (_) {}
  }
  // 版本对齐专用：与 applyMapUpdate 相同但静默（重连恢复不弹 "+N -M" 动画）
  function applyMapUpdateSilent(tree) {
    if (!_mindMap || !tree) return;
    // 抑制回声保存：updateData 触发 data_change → 自动保存会无意义递增版本
    window.__comindSuppressSave = true;
    try {
      _mindMap.updateData(tree);
    } finally {
      window.__comindSuppressSave = false;
    }
  }

  function setStreaming(on) {
    _streaming = on;
    document.getElementById("ai-send").classList.toggle("hidden", on);
    document.getElementById("ai-abort").classList.toggle("hidden", !on);
    // header 不显示「思考中」——聊天框内已有思考小窗实时展示
    // （aborting/switchingModel 等瞬时状态由各自的流程直接赋值 status）
    if (!on) {
      flushStreamRender();
      _currentBubble = null;
      _streamRaw = "";
      hideThinking();
    }
  }

  /* ── 思考小窗：thinking_start 出现、thinking_delta 流式更新、thinking_end 隐藏 ── */
  let _thinkEl = null, _thinkText = "", _thinkRaf = 0;
  function showThinking() {
    hideThinking();
    _thinkText = "";
    const box = document.getElementById("ai-messages");
    const div = document.createElement("div");
    div.className = "ai-thinking";
    div.innerHTML = '<div class="ai-thinking-title">💭 ' + t("thinking") + '</div><div class="ai-thinking-body"></div>';
    box.appendChild(div);
    autoScroll(box);
    _thinkEl = div;
  }
  function flushThinkingRender() {
    if (_thinkRaf) { cancelAnimationFrame(_thinkRaf); _thinkRaf = 0; }
    if (!_thinkEl) return;
    const body = _thinkEl.querySelector(".ai-thinking-body");
    if (!body) return;
    body.textContent = _thinkText;
    // 固定小窗内自动滚到底部，始终显示最新思考内容（overflow hidden 无滚动条）
    body.scrollTop = body.scrollHeight;
    autoScroll();
  }
  function appendThinking(delta) {
    if (!_thinkEl) showThinking();
    _thinkText += delta || "";
    if (!_thinkRaf) {
      _thinkRaf = requestAnimationFrame(flushThinkingRender);
    }
  }
  function hideThinking() {
    if (_thinkRaf) { cancelAnimationFrame(_thinkRaf); _thinkRaf = 0; }
    if (_thinkEl) { _thinkEl.remove(); _thinkEl = null; }
    _thinkText = "";
  }

  /* ── AI 改图：mindmap_update ── */
  // silent=true：不往聊天消息流弹「脑图已更新」气泡（后台其他分支的改图），
  // 但画布更新和 +N -M 动画照常（动画是全图画布变化提示，本来就该有）
  function applyMapUpdate(tree, stats, silent) {
    if (!_mindMap || !tree) return;
    // 用 updateData 而不是 setData：setData 会 CLEAR_ACTIVE_NODE + clearHistory +
    // reRender（强制全量重建节点实例、重算布局）→ 整图闪一下、用户正在编辑的
    // 节点被销毁（编辑内容丢失）。updateData 不设 reRender，节点实例按 uid 从
    // 缓存复用，只有数据变化的节点重算 → 默默增量修改，不闪不移动不丢编辑。
    // 后端 SSE 推来的 tree 就是纯节点树根 {data, children}，直接 updateData。
    // 抑制回声保存：AI 写盘后广播的树与磁盘一致，updateData 触发的 data_change
    // → 自动保存会无意义递增版本（双人协作死循环源头之一）
    window.__comindSuppressSave = true;
    try {
      _mindMap.updateData(tree);
    } finally {
      window.__comindSuppressSave = false;
    }
    if (!silent) addBubble("assistant", t("mapUpdated"));
    if (stats && (stats.added || stats.removed)) showMapDiffToast(stats);
  }

  /* ── 修改动画：页面底部按重力抛起 "+N -M" 符号（上抛 3s 到 60vh + 自由落体 3s）── */
  function showMapDiffToast(stats) {
    // 新 toast 前清掉旧的（避免动画叠加混乱）；旧 el 若残留则由其自身 timer 移除
    document.querySelectorAll(".ai-map-diff").forEach(function(o){ if (o.parentNode) o.parentNode.removeChild(o); });
    const el = document.createElement("div");
    el.className = "ai-map-diff";
    const parts = [];
    if (stats.added) parts.push('<span class="ai-diff-add">+' + stats.added + "</span>");
    if (stats.removed) parts.push('<span class="ai-diff-remove">-' + stats.removed + "</span>");
    el.innerHTML = '<span class="ai-diff-flag">✨</span>' + parts.join(" ");
    document.body.appendChild(el);
    // 动画 6s（上抛 3s + 下落 3s），结束后移除元素
    setTimeout(() => { if (el.parentNode) el.parentNode.removeChild(el); }, 6300);
  }

  /* ── 消息渲染 ──
   * 主渲染：markdown-it（vendor 本地包，支持表格/删除线/列表/代码块等 GFM）
   *          + katex（数学公式 \(...\) / $$...$$ / \[...\]）+ DOMPurify（XSS 兜底）
   * 流式安全：``` 围栏未闭合时按纯文本渲染（避免流式中途闪烁）。
   * vendor 脚本未加载（离线/旧包）时退回 renderMdFallback（旧正则渲染器）。 */
  let _mdInst = null;
  function getMd() {
    if (_mdInst || !window.markdownit) return _mdInst;
    _mdInst = window.markdownit({
      html: false, // 原始 HTML 转义为文本（XSS 安全）
      linkify: true,
      breaks: true // 聊天换行友好
    });
    const defaultLinkOpen = _mdInst.renderer.rules.link_open ||
      function (tokens, idx, options, env, self) {
        return self.renderToken(tokens, idx, options);
      };
    _mdInst.renderer.rules.link_open = function (tokens, idx, options, env, self) {
      tokens[idx].attrSet("target", "_blank");
      tokens[idx].attrSet("rel", "noopener noreferrer");
      return defaultLinkOpen(tokens, idx, options, env, self);
    };
    return _mdInst;
  }
  // 数学公式预处理：把 \(...\) / $$...$$ / \[...\] 替换成占位符，markdown-it 渲染完再还原 katex HTML
  function extractMath(part, math) {
    let s = part;
    s = s.replace(/\\\(([\s\S]*?)\\\)/g, function (_, body) {
      try {
        const idx = math.length;
        math.push('<span class="ai-math">' + window.katex.renderToString(body, { throwOnError: false, displayMode: false }) + "</span>");
        return "@@COMIND_MATH_" + idx + "@@";
      } catch (e) { return "\\(" + body + "\\)"; }
    });
    s = s.replace(/\$\$([\s\S]*?)\$\$/g, function (_, body) {
      try {
        const idx = math.length;
        math.push('<div class="ai-math-block">' + window.katex.renderToString(body, { throwOnError: false, displayMode: true }) + "</div>");
        return "@@COMIND_MATH_" + idx + "@@";
      } catch (e) { return "$$" + body + "$$"; }
    });
    s = s.replace(/\\\[([\s\S]*?)\\\]/g, function (_, body) {
      try {
        const idx = math.length;
        math.push('<div class="ai-math-block">' + window.katex.renderToString(body, { throwOnError: false, displayMode: true }) + "</div>");
        return "@@COMIND_MATH_" + idx + "@@";
      } catch (e) { return "\\[" + body + "\\]"; }
    });
    return s;
  }
  // GFM 兼容：表格可打断段落（GitHub 行为）。markdown-it 默认表格不打断段落，
  // 文本行紧跟表格头会被吞成表格第一行——在表格头前补空行。
  function fixTablesBefore(part) {
    const lines = part.split("\n");
    const out = [];
    for (let i = 0; i < lines.length; i++) {
      const line = lines[i];
      const next = lines[i + 1];
      // 表格头：| 开头且下一行是分隔行（| --- | ... |）
      const isSep = next && /^\s*\|?[\s:|-]+\|?\s*$/.test(next) && next.indexOf("-") >= 0;
      const prev = out.length ? out[out.length - 1].trim() : "";
      if (line.trim().indexOf("|") === 0 && isSep && prev !== "" && prev.indexOf("|") !== 0) {
        out.push(""); // 补空行，让表格独立成块
      }
      out.push(line);
    }
    return out.join("\n");
  }
  // 只把「独占一行（允许缩进）的 ```」当作代码围栏。
  // 正文里提到 ``` 符号（如「第 5 个 ```处」、代码里的正则 /```/g）不能算——
  // 否则整条消息会被误判为未闭合，降级成 markdown 原文（真实踩过的坑）。
  function fenceUnclosed(s) {
    let open = false;
    const lines = String(s || "").split("\n");
    for (let i = 0; i < lines.length; i++) {
      if (/^\s*```/.test(lines[i])) open = !open;
    }
    return open;
  }
  function renderMd(text, opts) {
    const s = String(text || "");
    // 围栏未闭合：流式中间态按纯文本渲染（避免块消失闪烁）；
    // 但 final=true（流结束/历史消息）时必须按 markdown 标准渲染——
    // 把未闭合的围栏当「延续到结尾的代码块」，否则一旦回复被中断（重启/断流），
    // 整条消息会降级成 markdown 原文（用户看到源码）。
    let src = s;
    if (fenceUnclosed(s)) {
      if (!(opts && opts.final)) return esc(s).replace(/\n/g, "<br>");
      src = s + "\n```";
    }
    const m = getMd();
    if (!m) return renderMdFallback(src); // vendor 未加载兜底
    let html;
    // 代码块内容不处理数学/表格：按行首围栏切分（与 fenceUnclosed 一致，防行内 ``` 误切分）
    const math = [];
    const lines = src.split("\n");
    const segs = [];
    let buf = [];
    let inFence = false;
    for (let i = 0; i < lines.length; i++) {
      const ln = lines[i];
      if (/^\s*```/.test(ln)) {
        if (inFence) {
          buf.push(ln);
          segs.push({ code: true, text: buf.join("\n") });
          buf = [];
          inFence = false;
        } else {
          if (buf.length) {
            segs.push({ code: false, text: buf.join("\n") });
            buf = [];
          }
          buf.push(ln);
          inFence = true;
        }
      } else {
        buf.push(ln);
      }
    }
    if (buf.length) segs.push({ code: inFence, text: buf.join("\n") });
    const out = segs.map((seg) => (seg.code ? seg.text : extractMath(fixTablesBefore(seg.text), math))).join("\n");
    html = m.render(out);
    if (math.length) {
      math.forEach(function (k, i) {
        html = html.split("@@COMIND_MATH_" + i + "@@").join(k);
      });
    }
    if (window.DOMPurify) html = window.DOMPurify.sanitize(html, { ADD_ATTR: ["target", "rel"] });
    return html;
  }
  /* ── 旧正则渲染器（vendor 未加载时的兜底；行级块渲染，不支持表格）── */
  function renderInline(s) {
    s = esc(s);
    s = s.replace(/`([^`]+)`/g, "<code>$1</code>");
    s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    s = s.replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<em>$2</em>");
    s = s.replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g,
      '<a href="$2" target="_blank" rel="noopener">$1</a>');
    return s;
  }
  function renderMdFallback(text) {
    const lines = String(text || "").split("\n");
    const out = [];
    let inCode = false, codeBuf = [];
    const flushCode = () => {
      if (codeBuf.length) {
        out.push('<div class="ai-code">' + esc(codeBuf.join("\n")) + "</div>");
        codeBuf = [];
      }
      inCode = false;
    };
    for (let i = 0; i < lines.length; i++) {
      const line = lines[i];
      const fence = line.match(/^```\w*\s*$/);
      if (fence) {
        if (inCode) flushCode(); else inCode = true;
        continue;
      }
      if (inCode) { codeBuf.push(line); continue; }
      const trimmed = line.trim();
      if (!trimmed) { out.push('<div class="ai-gap"></div>'); continue; }
      let block = "";
      if (/^#{1,4}\s/.test(trimmed)) {
        const level = trimmed.match(/^#{1,4}/)[0].length;
        block = '<div class="ai-h' + level + '">' + renderInline(trimmed.replace(/^#{1,4}\s*/, "")) + "</div>";
      } else if (/^&gt;\s?/.test(trimmed) || /^>\s?/.test(trimmed)) {
        block = '<div class="ai-quote">' + renderInline(trimmed.replace(/^&gt;\s?/, "").replace(/^>\s?/, "")) + "</div>";
      } else if (/^[-*+]\s+/.test(trimmed)) {
        block = '<div class="ai-li">• ' + renderInline(trimmed.replace(/^[-*+]\s+/, "")) + "</div>";
      } else if (/^\d+[.、]\s+/.test(trimmed)) {
        const m = trimmed.match(/^(\d+)[.、]\s+(.*)$/);
        block = '<div class="ai-li"><span class="ai-li-num">' + m[1] + ".</span> " + renderInline(m[2]) + "</div>";
      } else {
        block = '<div class="ai-line">' + renderInline(trimmed) + "</div>";
      }
      out.push(block);
    }
    if (inCode) {
      // 代码块未闭合（流式中间态）：剩余行按纯文本渲染，避免整个块消失闪烁
      codeBuf.forEach((l) => { if (l.trim()) out.push('<div class="ai-line">' + renderInline(l) + "</div>"); });
    }
    return out.join("");
  }
  // 给气泡挂「引用」按钮（幂等：流式重渲染会清掉 innerHTML，需补回）
  function attachQuoteBtn(div, role) {
    if (!div || div.querySelector(".ai-quote-btn")) return;
    const qb = document.createElement("button");
    qb.type = "button";
    qb.className = "ai-quote-btn";
    qb.textContent = "❝";
    qb.title = t("quoteMsg");
    qb.addEventListener("mousedown", (ev) => ev.preventDefault());  // 保住选区
    qb.addEventListener("click", (ev) => {
      ev.stopPropagation();
      const sel = selectionInBubble();
      if (sel && sel.bubble === div) setQuote(role, sel.text, { sel: true });
      else setQuote(role, bubblePlainText(div));
    });
    div.appendChild(qb);
  }
  function buildBubbleEl(role, html, rawText) {
    const div = document.createElement("div");
    div.className = "ai-bubble " + role;
    const content = document.createElement("div");
    content.className = "ai-bubble-content";
    content.innerHTML = html;
    div.appendChild(content);
    // 存原文（引用时用——比 innerText 干净，不混入按钮字样）
    if (rawText) div.dataset.rawText = rawText;
    // 微信式引用按钮：悬停气泡出现 ❝；若已在气泡内选中文字，则只引选中部分
    attachQuoteBtn(div, role);
    return div;
  }
  function addBubble(role, html, rawText) {
    const box = document.getElementById("ai-messages");
    const div = buildBubbleEl(role, html, rawText);
    box.appendChild(div);
    // 用户翻历史时不抢滚动，只在贴底时跟随；非贴底时浮标提示有新内容
    autoScroll(box);
    updateJumpBtn(true);
    return div;
  }
  function flushStreamRender() {
    if (_deltaRaf) { cancelAnimationFrame(_deltaRaf); _deltaRaf = 0; }
    if (!_currentBubble || !_streamRaw) return;
    _currentBubble.dataset.rawText = _streamRaw;
    const content = _currentBubble.querySelector(".ai-bubble-content") || _currentBubble;
    content.innerHTML = renderMd(_streamRaw);
    if (content === _currentBubble) attachQuoteBtn(_currentBubble, "assistant");
    autoScroll();
    updateJumpBtn(false);
  }
  // 流结束/中断时把最后一个气泡用最终模式重渲染一次：
  // 流式阶段未闭合的代码围栏当时降级成纯文本，收尾必须恢复成正常的 markdown
  function finalizeLastBubble() {
    flushStreamRender();
    const box = document.getElementById("ai-messages");
    if (!box) return;
    const all = box.querySelectorAll(".ai-bubble.assistant");
    const el = all[all.length - 1];
    if (!el) return;
    const raw = el.dataset.rawText;
    if (!raw) return;
    const content = el.querySelector(".ai-bubble-content") || el;
    content.innerHTML = renderMd(raw, { final: true });
    attachQuoteBtn(el, "assistant");
  }
  function appendDelta(text) {
    if (!_currentBubble) {
      _currentBubble = addBubble("assistant", "");
      _streamRaw = "";
    }
    _streamRaw += text || "";
    if (!_deltaRaf) {
      _deltaRaf = requestAnimationFrame(flushStreamRender);
    }
  }
  function appendToolCall(name, args) {
    flushStreamRender();
    const box = document.getElementById("ai-messages");
    const div = document.createElement("div");
    div.className = "ai-tool-call";
    const s = args ? JSON.stringify(args) : "";
    div.textContent = "🔧 " + name + "(" + (s.length > 70 ? s.slice(0, 70) + "…" : s) + ")";
    div.title = s;
    box.appendChild(div);
    autoScroll(box);
    updateJumpBtn(true);
    _currentBubble = null; // 工具调用后开启新气泡
    _streamRaw = "";
  }

  /* ── 历史 ── */
  // 历史用户消息两种协议原文→渲染：
  //   1. [QUOTE role=assistant]...[/QUOTE]（微信式引用历史消息）→ 引用块
  //   2. [NODE_ASSIST ...]（引用脑图节点求助）→ 可点击 chip
  function renderUserMsg(text) {
    let src = text || "";
    let prefix = "";
    const mq = src.match(/^\[QUOTE role=([^\]]*)\]([\s\S]*?)\[\/QUOTE\][ \t]*\n?/);
    if (mq) {
      prefix = msgQuoteHtml((mq[1] || "assistant").trim(), mq[2].trim());
      src = src.slice(mq[0].length);
    }
    return prefix + renderUserMsgBody(src);
  }
  function renderUserMsgBody(text) {
    if (!text || !text.startsWith("[NODE_ASSIST")) return esc(text);
    const lines = text.split("\n");
    const m = lines[0].match(/^\[NODE_ASSIST(?: uid=([^\]]*))?\]\s*用户在节点「([\s\S]*?)」上求助\s*$/);
    if (!m) return esc(text);
    // 收集引用列表（含首行第一个引用）
    const ql = [{ uid: m[1] || "", text: m[2] }];
    const bodyLines = [];
    for (let i = 1; i < lines.length; i++) {
      const ln = lines[i].trim();
      if (!ln) continue;
      if (ln.startsWith("[该节点的备注内容：")) continue;
      const rm = ln.match(/^\[引用(\d+)\] uid=([^\s「」]*) 「([\s\S]*?)」(?:（备注：.*）)?$/);
      if (rm) {
        const idx = parseInt(rm[1], 10);
        ql[idx - 1] = { uid: rm[2], text: rm[3] };
        continue;
      }
      if (ln.startsWith("引用节点")) continue;
      bodyLines.push(ln);
    }
    const body = bodyLines.join("\n").trim();
    // [引用N] 占位符还原成 chip（历史消息保留 chip 样式，节点可点击定位）
    const chipHtml = (q) => {
      const label = (q.text || "").length > 20 ? q.text.slice(0, 20) + "…" : (q.text || "");
      return '<span class="ai-quote-chip" data-uid="' + esc(q.uid || "") + '" data-full-text="' +
        esc(q.text || "") + '"><span>📎 ' + esc(label) + "</span></span>";
    };
    let out = "";
    const refRe = /\[引用(\d+)\]/g;
    let last = 0, rm2;
    while ((rm2 = refRe.exec(body)) !== null) {
      out += esc(body.slice(last, rm2.index));
      const q = ql[parseInt(rm2[1], 10) - 1];
      out += q ? chipHtml(q) : rm2[0];
      last = rm2.index + rm2[0].length;
    }
    out += esc(body.slice(last));
    return out || (ql.length ? ql.map(chipHtml).join(" ") : "");
  }
  function loadHistory(force) {
    const ep = _viewEpoch;
    fetch(api("history")).then((r) => r.json()).then((msgs) => {
      if (ep !== _viewEpoch) return;
      const box = document.getElementById("ai-messages");
      if (!box || !msgs || !msgs.length) return;
      // 内容签名：磁盘历史一模一样就不重渲染。SSE 重连会触发 loadHistory(true)，
      // 过去直接 innerHTML="" 重建整块消息区 → 每建一条气泡就 scrollTop=底部，
      // 用户正在往上翻历史时被拽回最下面（本 bug 的根因之一）。
      const sig = _currentBranch + "\u0000" + _currentSessionFile + "\u0000" +
        msgs.map((m) => m.role + "\u0001" + (m.text || "").length).join("\u0002");
      if (box.dataset.histSig === sig && box.children.length > 0) return;
      // 非强制模式：已有内容就不动（避免和流式气泡重复）
      if (!force && box.children.length > 0) return;
      // 渲染前记住位置：贴底 → 渲染后继续贴底；正在翻历史 → 原位置不动
      const prevTop = box.scrollTop;
      const wasBottom = _stickBottom && isNearBottom(box);
      if (force) box.innerHTML = "";
      const frag = document.createDocumentFragment();
      msgs.forEach((m) => {
        if (m.role === "user") frag.appendChild(buildBubbleEl("user", renderUserMsg(m.text)));
        else if (m.role === "assistant" && m.text) frag.appendChild(buildBubbleEl("assistant", renderMd(m.text, { final: true }), m.text));
      });
      box.appendChild(frag);
      box.dataset.histSig = sig;
      if (wasBottom) {
        _stickBottom = true;
        box.scrollTop = box.scrollHeight;
      } else {
        // 历史内容未变，scrollTop 可直接回位（上方节点高度没变）
        box.scrollTop = prevTop;
        _stickBottom = isNearBottom(box);
      }
      updateJumpBtn(false);
    }).catch(() => {});
  }

  /* ── Agent 列表（多 agent 并行）── */
  function currentAgent() {
    return _agents.find((a) => (a.branch_uid || "") === _currentBranch) || null;
  }
  function currentAgentHandle() {
    const ag = currentAgent();
    if (ag && ag.handle) return ag.handle;
    if (!_currentBranch) return "root";
    return "";   // 刚建/刚切、agents 还没刷新回来
  }
  function loadAgentLabel() {
    const el = document.getElementById("ai-agent-label");
    if (!el) return;
    const ag = currentAgent();
    let display = (ag && (ag.display_label || ag.label)) ? (ag.display_label || ag.label)
      : (_pendingBranchLabel ? _pendingBranchLabel.slice(0, 5) : t("rootAgent"));
    if (ag && ag.deleted) display = t("deleted");
    // 带上短码：面板窄，标签本身只显示 4 字 + @handle，完整名字进 title
    const handle = currentAgentHandle();
    const showHandle = prefGet("handle");
    el.textContent = (handle && showHandle) ? display + " @" + handle : display;
    el.title = t("agentHandleHint", { handle: handle ? "@" + handle : "—" });
    el.classList.toggle("is-branch", !!_currentBranch);
  }
  /* 双击分支标签：复制该助理短码，聊天/给外部 AI 时可以直接引用 */
  function copyAgentHandle(e) {
    if (e) { e.preventDefault(); e.stopPropagation(); }
    const handle = currentAgentHandle();
    if (!handle) { toast(t("agentHandlePending")); return; }
    const tag = "@" + handle;
    copyText(tag, t("agentHandleCopied", { tag: tag }));
  }
  /* 当前分支的活跃 session 收敛进前端状态。
     `_currentSessionFile` 为空时（刚新建会话 / 刚切分支）用后端已落定的活跃 session 回填，
     并把 lastView 记成它——刷新后要恢复的就是「用户正在用的那个会话」。
     仅在用户没有明确查看某个 session 时填充，避免 3s 轮询把用户正在看的会话覆盖掉。 */
  function reconcileCurrentSession() {
    const cur = _agents.find((a) => (a.branch_uid || "") === _currentBranch);
    if (cur && cur.session_file) {
      if (!_currentSessionFile) {
        _currentSessionFile = cur.session_file;
        markRead(_currentSessionFile);  // 正在查看 = 已读，历史列表不显示红点
        recordLastView(_currentSessionFile, _currentBranch);  // 记住"上次查看"，刷新后恢复
      }
    } else if (cur && _currentBranch && !_currentSessionFile) {
      // 分支已绑定但还没发消息（无 session 文件）——记住分支本身，
      // 否则关面板重开会丢新分支、恢复旧 session
      _currentSessionFile = "";
      recordLastView("", _currentBranch);
    }
  }

  function refreshAgents(cb) {
    fetch(api("agents")).then((r) => r.json()).then((list) => {
      _agents = list || [];
      loadAgentLabel();
      reconcileCurrentSession();
      if (cb) cb(_agents);
    }).catch(() => {});
  }
  /* ── 后台 agent 状态轮询：检测其他分支开始/完成，header 显示活跃计数 ── */
  function startPolling() {
    if (_pollTimer) return;
    _agentsSnapshot = {};   // 重置快照：首轮只建基线，不误报
    _pollTimer = setInterval(pollTick, 3000);
    pollTick();
  }
  function stopPolling() { if (_pollTimer) { clearInterval(_pollTimer); _pollTimer = null; } }
  function agentLabelOf(branch, list) {
    const ag = (list || []).find((a) => (a.branch_uid || "") === branch);
    if (ag && ag.deleted) return t("deleted");
    if (ag && (ag.display_label || ag.label)) return (ag.display_label || ag.label);
    return branch ? branch.slice(0, 5) : t("rootAgent");
  }
  function pollTick() {
    if (document.hidden) return;
    // SSE 健康检查：EventSource 断线（readyState≠OPEN）时浏览器自动重连可能
    // 很慢/失败（真机移动端省电模式常见），主动重建连接 + 补拉历史
    if (_es && _es.readyState !== 1) {
      if (!connectSSE()) recoverStreamState();
    }
    fetch(api("agents")).then((r) => r.json()).then((list) => {
      const prevSnap = _agentsSnapshot;   // 先存旧快照：下面要拿它算"上一轮是否在跑"
      const snap = {};
      (list || []).forEach((a) => { snap[a.branch_uid || ""] = !!a.streaming; });
      // 后台 agent 开始/完成 → toast（当前分支的状态由 SSE 管，不重复通知）
      Object.keys(snap).forEach((b) => {
        if (b === _currentBranch) return;
        const cur = !!snap[b];
        const prev = _agentsSnapshot[b] === undefined ? cur : !!_agentsSnapshot[b];
        if (cur && !prev) toast(t("agentStarted", { name: agentLabelOf(b, list) }));
        else if (!cur && prev) toast(t("agentDone", { name: agentLabelOf(b, list) }));
      });
      // 本函数同时是 _agents 的周期性同步点：has_history / label / session_file
      // 都从这里读（newAgentFor 判定「已交流过 → 新开一轮」依赖它）。此前只更新
      // streaming 快照、不写回 _agents，导致「刚聊完 → Ctrl+Alt+N / ＋」读到陈旧的
      // has_history=false，走幂等分支 —— 快捷键静默不新建会话。
      _agents = list || [];
      reconcileCurrentSession();
      // 当前分支 streaming true→false：agent 完成。若 SSE 正常，消息已实时
      // 渲染（loadHistory 检测 box 非空会跳过）；若 SSE 断线（真机移动端常见），
      // box 为空 → loadHistory 从磁盘补拉 → 用户不需要刷新也能看到回复
      const curStreaming = snap[_currentBranch] === undefined ? false : !!snap[_currentBranch];
      const prevStreaming = prevSnap[_currentBranch] === undefined ? false : !!prevSnap[_currentBranch];
      if (prevStreaming && !curStreaming && !_streaming) loadHistory();
      _agentsSnapshot = snap;   // 本轮快照存为下轮的"上一轮"（上面两处对比都用它）
      // header 活跃计数：其他分支正在工作的数量
      const busy = Object.keys(snap).filter((b) => snap[b] && b !== _currentBranch).length;
      const el = document.getElementById("ai-busy");
      if (el) {
        el.classList.toggle("hidden", busy === 0);
        el.textContent = busy > 0 ? "🔄 " + busy : "";
      }
      // 历史列表打开时自动刷新（未读红点/进行中状态实时更新）
      const listEl = document.getElementById("ai-session-list");
      if (listEl && !listEl.classList.contains("hidden")) refreshSessionList();
    }).catch(() => {});
  }
  function switchAgent(branch) {
    if ((branch || "") === _currentBranch) {
      return;
    }
    _currentBranch = branch || "";
    _currentSessionFile = "";  // 等待 refreshAgents 同步新分支活跃会话
    _pendingBranchLabel = "";  // 已存在的 agent 从后端拿 label
    setStreaming(false);  // 清掉旧 session 的"思考中/中止"UI 残留
    disconnectSSE();
    loadSessionStats();   // 切分支：用量条要换成新分支的数字
    clearMessages();
    document.getElementById("ai-session-list").classList.add("hidden");
    loadAgentLabel();
    loadHistory();
    connectSSE();
    recoverStreamState();
  }
  function newAgent() {
    // 新建 agent：绑定当前选中节点所在分支；未选中 = 整张脑图（root）
    const node = activeNode();
    _pendingBranchLabel = node ? stripHtml(node.nodeData.data.text || "") : "";
    newAgentFor(node ? (node.nodeData.data.uid || "") : "");
  }
  function newAgentFor(branch) {
    // 决策前先取**即时** agents：has_history 随每次对话变化，缓存值可能是陈旧的
    // false（曾出现「刚聊完按 Ctrl+Alt+N / ＋ 静默不新建会话」）。取不到就用缓存
    // 兜底，不阻塞新建。pollTick 现在也会写回 _agents，这里再加一道即时读取。
    fetch(api("agents"))
      .then((r) => r.json())
      .then((list) => { _agents = list || []; loadAgentLabel(); })
      .catch(() => {})
      .then(() => newAgentForDecided(branch));
  }

  function newAgentForDecided(branch) {
    // 「+」/ Ctrl+Alt+N 语义（上下文敏感）：
    // - 该分支已交流过（has_history）→ 新开一轮（reset 清会话，旧文件保留在历史）
    //   后端 reset 在 pi 正忙时只 detach（不 kill），旧进程后台跑完不被打断。
    // - 该分支未交流/无 session（幂等）→ 只切换，不重复创建/reset
    const ag = _agents.find((a) => (a.branch_uid || "") === (branch || ""));
    const hasHistory = ag && ag.has_history;
    const doSwitch = () => {
      _viewEpoch++;
      _currentBranch = branch || "";
      _currentSessionFile = "";  // 新建/切换后等待 agents 刷新同步活跃会话
      loadSessionStats();  // 新分支可能是空会话，用量条也该立即归零/换新
      // 立刻记住分支（不等 refreshAgents）：新分支还没发消息没有 session 文件，
      // 用户关面板再开时能恢复到该分支，而不是旧的 lastView session
      if (branch) recordLastView("", branch);
      if (!branch) _pendingBranchLabel = "";  // root 用固定文案
      setStreaming(false);  // 清掉旧 session 的"思考中/中止"UI 残留
      disconnectSSE();
      clearMessages();
      document.getElementById("ai-session-list").classList.add("hidden");
      const rlist = document.getElementById("ai-rollback-list");
      if (rlist) rlist.classList.add("hidden");
      loadAgentLabel();
      refreshAgents();
      if (!connectSSE()) recoverStreamState();
    };
    if (hasHistory) {
      // 已交流过：reset 新开一轮（旧会话文件保留在历史列表）。
      // 后端对忙碌 session 做 detach（不 kill），始终返回 ok，新 SSE 连接
      // 触发 get_or_spawn 创建新 session。旧 pi 进程后台跑完由 reaper 清理。
      fetch(api("reset", branch), { method: "POST" })
        .then((r) => r.json())
        .then(() => { doSwitch(); })
        .catch(() => {});
    } else {
      // 未交流/新分支：幂等切换，不产生新会话
      doSwitch();
    }
  }

  /* ── 历史会话（全部 session 按时间混排，分支降级为行内标签）── */
  function toggleSessions() {
    const list = document.getElementById("ai-session-list");
    if (!list.classList.contains("hidden")) { list.classList.add("hidden"); return; }
    list.classList.remove("hidden");
    _sessionPage = 0;  // 每次打开回到最新一页
    refreshSessionList();
  }
  // 分页条：‹ 1/3 ›，disabled 态随页码更新。放列表底部。
  function renderSessionPager(list, total) {
    const pages = Math.max(1, Math.ceil(total / _sessionPageSize));
    const pager = document.createElement("div");
    pager.className = "ai-session-pager";
    const prev = document.createElement("button");
    prev.textContent = "‹";
    prev.disabled = _sessionPage <= 0;
    prev.addEventListener("click", () => { if (_sessionPage > 0) { _sessionPage--; refreshSessionList(); } });
    const info = document.createElement("span");
    info.textContent = (_sessionPage + 1) + " / " + pages;
    const next = document.createElement("button");
    next.textContent = "›";
    next.disabled = _sessionPage >= pages - 1;
    next.addEventListener("click", () => { if (_sessionPage < pages - 1) { _sessionPage++; refreshSessionList(); } });
    pager.appendChild(prev);
    pager.appendChild(info);
    pager.appendChild(next);
    list.appendChild(pager);
  }
  function refreshSessionList() {
    const list = document.getElementById("ai-session-list");
    if (!list || list.classList.contains("hidden")) return;
    fetch(apiQuery("all_sessions", { offset: _sessionPage * _sessionPageSize, limit: _sessionPageSize }))
      .then((r) => r.json()).then((res) => {
        const items = res.items || [];
        const total = res.total || items.length;
        const pages = Math.max(1, Math.ceil(total / _sessionPageSize));
        // session 被删后页码可能越界：回退到最后一页重取
        if (_sessionPage >= pages) { _sessionPage = pages - 1; refreshSessionList(); return; }
        list.innerHTML = "";
        if (!total) {
          list.innerHTML = '<div class="ai-session-item">' + t("noHistory") + '</div>';
          return;
        }
        items.forEach((it) => {
          const div = document.createElement("div");
          // 高亮判定：纯前端逻辑——当前正在查看的 session 文件才标 active
          const isActive = it.file === _currentSessionFile;
          // 未读：最后消息时间 > 用户上次查看时间（+1s 容差），且不是当前查看的
          const isUnread = !isActive && (it.modified || 0) > (readTs(it.file) || 0) + 1;
          div.className = "ai-session-item" + (isActive ? " active" : "") + (isUnread ? " unread" : "");
          const d = new Date((it.modified || 0) * 1000);
          const time = d.toLocaleString(lang().startsWith("zh") ? "zh-CN" : "en-US", { month: "numeric", day: "numeric", hour: "numeric", minute: "numeric" });
          const branchTag = it.branch_uid
            ? '<span class="ai-session-branch">' + esc(it.deleted ? t("deleted") : (it.display_label || it.branch_label || it.branch_uid.slice(0, 5))) + "</span>"
            : '<span class="ai-session-branch root">root</span>';
          const msgCount = '<span class="ai-session-count">' + it.user_messages + t("nMessages") + "</span>";
          const dot = isUnread ? '<span class="ai-dot"></span>' : "";
          const spin = it.streaming ? '<span class="ai-spin" title="' + t("working") + '"></span>' : "";
          div.innerHTML = dot + spin + "<span class='ai-session-time'>" + time + "</span>" + branchTag + msgCount;
          div.title = it.name + (it.deleted ? " — " + t("deleted") : (it.branch_label ? " — " + it.branch_label : "")) + (it.streaming ? " [" + t("working") + "]" : "");
          div.dataset.file = it.file;
          div.dataset.branch = it.branch_uid || "";
          div.dataset.focus = it.focus_uid || "";
          div.dataset.focusUids = JSON.stringify(it.focus_uids || []);
          div.addEventListener("click", () => switchSession(it.file, it.branch_uid || "", it.focus_uid || "", it.focus_uids || []));
          list.appendChild(div);
        });
        renderSessionPager(list, total);
      }).catch(() => {});
  }
  function switchSession(file, branch, focusUid, focusUids) {
    // 已在查看目标 session，短路（避免无谓断开重连/重建）
    if (file === _currentSessionFile && (branch || "") === _currentBranch) {
      // 短路也要做画布版本对齐：可能错过了其他分支的 mindmap_update 广播
      recoverStreamState();
      return;
    }
    const ep = ++_viewEpoch;
    fetch(api("switch", branch), {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_file: file }),
    }).then(() => {
      if (ep !== _viewEpoch) return;
      _currentBranch = branch || "";  // 切 session 时同步分支上下文
      _currentSessionFile = file;     // 前端维护当前查看的 session
      loadSessionStats();             // 切 session：用量条跟当前分支走
      markRead(file);                 // 正在查看 = 已读
      recordLastView(file, branch || "");  // 记住"上次查看"，刷新后恢复
      // 跟随偏好（默认开）：优先对焦最近一次改图批次的根节点（focusUid），
      // 没有则退回 session 绑定分支根；root session 两者皆空则不动
      if (prefFollowBranch() && _mindMap) {
        const targetUid = (focusUid || "").trim() || _currentBranch || "";
        if (targetUid) focusNode(targetUid);
        // 对焦后给最近改动的那批节点画包围盒呼吸动画，提示『agent 上次改了这里』
        showFocusBox(focusUids);
      }
      // 焦点还给画布：否则焦点留在输入框/面板按钮上，方向键会被快捷键守卫屏蔽
      blurPanelFocus();
      setStreaming(false);  // 清掉旧 session 的"思考中/中止"UI 残留
      disconnectSSE();
      clearMessages();
      document.getElementById("ai-session-list").classList.add("hidden");
      const rlist = document.getElementById("ai-rollback-list");
      if (rlist) rlist.classList.add("hidden");
      loadAgentLabel();
      refreshAgents();
      loadHistory();
      if (!connectSSE()) recoverStreamState();  // 与目标 session 的实际 streaming 状态对齐
    }).catch(() => {});
  }

  /* ── 快捷键：Ctrl+Alt+PageUp/PageDown 按更新时间切换会话 ── */
  // dir=-1 上一个（更新的，历史列表更靠前）；dir=1 下一个（更旧的）
  // 历史列表 = /api/all_sessions，按最后对话时间倒序
  function stepSession(dir) {
    const panel = document.getElementById("ai-panel");
    if (!panel || panel.classList.contains("hidden")) return;
    fetch(apiQuery("all_sessions", { limit: 0 })).then((r) => r.json()).then((res) => {
      const items = res.items || [];
      if (!items || !items.length) return;
      const idx = items.findIndex((it) => it.file === _currentSessionFile);
      const nextIdx = idx === -1 ? 0 : idx + dir;
      const target = items[nextIdx];
      if (!target) return; // 边界不循环，保持简单可预期
      switchSession(target.file, target.branch_uid || "", target.focus_uid || "", target.focus_uids || []);
    }).catch(() => {});
  }

  /* ── 轮次回滚（按对话轮次线性回滚）── */
  // 占位符判断：兼容中英两种语言（session 语言可能与当前 UI 语言不同）
  function isPlaceholderMsg(s) {
    return !s || s === "（引用节点求助）" || s === "(Assist with node)";
  }
  // 把消息文本里的 [引用N] 占位符还原成可读的 📎 节点文本（quoted_list 提供对应节点）
  function replaceRefPlaceholders(text, quotedList) {
    if (!quotedList || !quotedList.length) return text;
    return (text || "").replace(/\[引用(\d+)\]/g, (m, n) => {
      const q = quotedList[parseInt(n, 10) - 1];
      return q && q.text ? "📎" + q.text : m;
    });
  }
  // 轮次显示文本：纯引用 → 📎 节点文本列表（有区分度）；混合 → 原文（[引用N] 还原成 📎）；普通 → 原文
  function rollbackDisplay(quotedList, userMsg) {
    const ql = quotedList || [];
    const rest = isPlaceholderMsg(userMsg) ? "" : (userMsg || "");
    if (rest) {
      // 混合轮次：显示用户原文（占位符还原成 📎 节点文本），保留编排顺序
      return replaceRefPlaceholders(rest, ql).trim() || (ql.length ? ql.map((q) => "📎" + (q.text || "")).join(" ") : "");
    }
    if (ql.length) {
      // 纯引用轮次：显示引用节点列表
      return ql.map((q) => "📎" + (q.text || "")).join(" ");
    }
    return t("nodeAssistFallback");
  }
  function toggleRollbackList() {
    const list = document.getElementById("ai-rollback-list");
    if (!list.classList.contains("hidden")) { list.classList.add("hidden"); return; }
    document.getElementById("ai-session-list").classList.add("hidden");
    list.classList.remove("hidden");
    refreshRollbackList();
  }
  function refreshRollbackList() {
    const list = document.getElementById("ai-rollback-list");
    if (!list || list.classList.contains("hidden")) return;
    fetch(api("turns"))
      .then((r) => r.json()).then((turns) => {
        list.innerHTML = '<div class="ai-rollback-head">' + t("rollbackTitle") + "</div>";
        if (!turns || !turns.length) {
          list.innerHTML += '<div class="ai-session-item">' + t("rollbackEmpty") + "</div>";
          return;
        }
        // 越新的轮次排越靠前（后端返回按 jsonl 顺序=旧→新，这里反转）
        turns = turns.slice().reverse();
        turns.forEach((tn) => {
          const div = document.createElement("div");
          div.className = "ai-session-item rollback-item";
          const d = new Date((tn.ts || 0) * 1000);
          const time = d.toLocaleString(lang().startsWith("zh") ? "zh-CN" : "en-US", { month: "numeric", day: "numeric", hour: "numeric", minute: "numeric" });
          // 纯引用轮次显示引用节点文本（有区分度），否则显示用户消息
          const display = rollbackDisplay(tn.quoted_list, tn.user_msg || "");
          const s = tn.diff_summary || {};
          const parts = [];
          if (s.add) parts.push("+" + s.add);
          if (s.update_text) parts.push("~" + s.update_text);
          if (s.delete) parts.push("-" + s.delete);
          if (s.move) parts.push("↔" + s.move);
          const badge = parts.length ? '<span class="ai-rollback-badge">' + parts.join(" ") + "</span>" : "";
          div.innerHTML = "<span class='ai-session-time'>" + time + "</span><span class='ai-rollback-msg'>" + esc(display) + "</span>" + badge;
          div.title = display;
          div.addEventListener("click", () => handleRollback(tn));
          list.appendChild(div);
        });
      }).catch(() => {});
  }
  function handleRollback(turn) {
    const preview = rollbackDisplay(turn.quoted_list, turn.user_msg || "");
    if (!window.confirm(t("rollbackConfirm", { msg: preview.slice(0, 30) }))) return;
    fetch(api("rollback"), {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ user_msg_idx: turn.user_msg_idx, branch_uid: _currentBranch }),
    }).then((r) => r.json()).then((res) => {
      if (!res.ok) { toast(t("rollbackFail", { err: res.error || "?" })); return; }
      // 回滚成功：后端 session 已截断 + 脑图已恢复
      _viewEpoch++;
      setStreaming(false);
      _chipUndo.length = 0;
      disconnectSSE();
      clearMessages();
      // 回滚的那一轮如果引用了历史消息，把引用块也一并放回（可直接重发）
      if (res.quote && res.quote.text) setQuote(res.quote.role, res.quote.text);
      document.getElementById("ai-rollback-list").classList.add("hidden");
      // 把目标轮那句话放回输入框（可直接编辑重发）：
      // 用户发了什么就放回什么——引用轮次放回 chip（引用节点已不存在则不放），
      // 文本按原文放回，引用位置用 chip 还原（保留用户编排顺序）
      const input = document.getElementById("ai-input");
      input.innerHTML = "";
      let placed = false;
      const rqList = res.quoted_list || [];
      const rqExists = res.quoted_list_exists || [];
      // 旧格式纯引用轮次的占位符不是用户输入，不参与回填
      let rqMsg = isPlaceholderMsg(res.user_msg) ? "" : (res.user_msg || "");
      // 按 [引用N] 占位符顺序重建输入框：chip 存在则放 chip，否则丢弃占位符
      const refRe = /\[引用(\d+)\]/g;
      let last = 0, m, matchedRef = false;
      while ((m = refRe.exec(rqMsg)) !== null) {
        matchedRef = true;
        if (m.index > last) {
          input.appendChild(document.createTextNode(rqMsg.slice(last, m.index)));
        }
        const qi = parseInt(m[1], 10) - 1;
        const q = rqList[qi];
        if (q && q.uid && rqExists[qi]) {
          insertQuoteChip(q.uid, q.text || "", q.note || "");
          placed = true;
        }
        last = m.index + m[0].length;
      }
      if (last < rqMsg.length) {
        input.appendChild(document.createTextNode(rqMsg.slice(last)));
        placed = true;
      }
      if (!matchedRef && rqList.length) {
        for (let i = 0; i < rqList.length; i++) {
          const q = rqList[i];
          if (q && q.uid && rqExists[i]) {
            insertQuoteChip(q.uid, q.text || "", q.note || "");
            placed = true;
          }
        }
      }
      if (placed) input.focus();
      if (typeof res.ver === "number") window.__comindMapVer = res.ver;
      // 画布刷新：silent=true 不提前插气泡，避免短路随后的 loadHistory(true)
      if (res.tree) applyMapUpdate(res.tree, res.stats, true);
      loadHistory(true);  // 截断后的历史
      loadSessionStats();
      refreshAgents();    // 更新 label / 活跃 session
      if (!connectSSE()) recoverStreamState();
      // 成功提示极简：正常只弹「撤销成功」；异常情况最多追加一条关键信息
      toast(t("rollbackDone"));
      const skipped = res.skipped || [];
      if (skipped.length) toast(t("rollbackSkipped", { n: skipped.length }));
      else if (res.map_restored === false) toast(t("rollbackNoMap"));
    }).catch(() => toast(t("rollbackFail", { err: "network" })));
  }
  /* ── 发送 / 中止 / 新建 ── */
  function syncMap() {
    if (!_mindMap) return Promise.resolve();
    return fetch(api("sync"), {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(_mindMap.getData()),
    }).catch(() => {});
  }
  // 提取输入框内容：chip 原位替换成 [引用N] 占位符（保留用户编排顺序），
  // 同时返回按出现顺序的 quotes 数组。用户怎么写的就怎么发。
  function collectInputMessage() {
    const input = document.getElementById("ai-input");
    const quotes = [];
    let text = "";
    let refIdx = 0;
    input.childNodes.forEach((node) => {
      if (node.nodeType === Node.TEXT_NODE) {
        text += node.textContent;
      } else if (node.classList && node.classList.contains("ai-quote-chip")) {
        refIdx++;
        quotes.push({
          uid: node.dataset.uid || "",
          text: node.dataset.fullText || "",
          note: node.dataset.note || "",
        });
        text += "[引用" + refIdx + "]";
      } else {
        text += node.textContent || "";
      }
    });
    return { text: text.trim(), quotes };
  }
  function getInputText() {
    return collectInputMessage().text;
  }
  function collectQuotes() {
    return collectInputMessage().quotes;
  }
  function sendMessage() {
    if (_streaming || _sending) return;
    const { text: msg, quotes } = collectInputMessage();
    if (!msg && !quotes.length) return;
    _sending = true;
    _chipUndo.length = 0;
    const input = document.getElementById("ai-input");
    input.innerHTML = "";
    // 气泡显示也按用户原顺序：把 [引用N] 占位符还原成 chip 样式
    let shown = "";
    const parts = msg.split(/\[引用(\d+)\]/g);
    for (let i = 0; i < parts.length; i++) {
      if (i % 2 === 0) {
        shown += esc(parts[i]);
      } else {
        const q = quotes[parseInt(parts[i], 10) - 1];
        if (q) shown += '<span style="opacity:.75">📎' + esc(q.text.slice(0, 15)) + "…</span>";
      }
    }
    _stickBottom = true;  // 主动发消息 = 用户想看回复，强制回到底部
    // 微信式引用：把引用的历史消息随本次提问一起发给后端（agent 据此理解“上面那条”）
    const quote = _pendingQuote ? { role: _pendingQuote.role, text: _pendingQuote.text } : null;
    const quoteHtml = quote ? msgQuoteHtml(quote.role, quote.text) : "";
    addBubble("user", quoteHtml + (shown || (quotes.length ? '📎<span style="opacity:.75">' + esc(quotes[0].text.slice(0, 15)) + "…</span>" : "")));
    clearQuote();   // 引用只跟随一次发送
    setStreaming(true);
    const context = quotes.length ? { quoted_nodes: quotes } : null;
    syncMap().then(() => {
      // 确保 SSE 接收通道已建立且连接打开：switchSession/restoreBranch 是异步流程，
      // connectSSE 可能在 .then 里延迟执行；且 EventSource 断线后对象仍在
      // （readyState≠OPEN）——用户发消息时若连接未就绪，回复会静默丢失
      if (!_es || _es.readyState !== 1) connectSSE();
      return fetch(api("prompt"), {
        method: "POST", headers: { "Content-Type": "application/json", "X-Lang": lang() },
        body: JSON.stringify({ message: msg || t("nodeAssistFallback"), context, quote, branch_uid: _currentBranch }),
      }).then((r) => {
        _sending = false;
        if (!r.ok) {
          return r.text().then((text) => {
            addBubble("assistant", "[Error] " + esc(text || r.statusText));
            setStreaming(false);
          });
        }
      });
    }).catch((err) => {
      _sending = false;
      addBubble("assistant", "[Error] " + esc(err && err.message ? err.message : "Request failed"));
      setStreaming(false);
    });
  }
  function abortChat() {
    _sending = false;
    // 秒停：立即恢复 UI（清思考小窗、恢复发送按钮），不显示「停止中」
    // 后端 abort 在后台处理（pi 快速停止，超时强制 kill）
    setStreaming(false);
    fetch(api("abort"), { method: "POST" }).catch(() => {});
  }

  function onInputKeydown(e) {
    // Ctrl/Cmd+Z：删掉最近插入的引用 chip（chip 不在浏览器原生撤销栈里）
    const isUndo = (e.ctrlKey || e.metaKey) && !e.shiftKey &&
      (e.key === "z" || e.key === "Z" || e.code === "KeyZ");
    if (isUndo && undoQuoteChip()) { e.preventDefault(); return; }
    if (e.isComposing || e.keyCode === 229) return;
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendMessage(); return; }
    // Esc 由 installEscBackToCanvas 的 document 级监听统一处理（焦点不在输入框时也要生效）
  }

  /* ── Esc：退出 AI 面板焦点 → 回到画布 + 居中当前选中节点 ──
   * 只挂在 #ai-input 上时，聊完天去画布点选节点（焦点在画布）再按 Esc 就什么都不做——
   * 这是「明明选中了节点，按 Esc 却不居中」的根因。改成 document 级监听：
   * 面板打开时，除面板里的文本域/节点文字编辑框外，Esc 一律回到画布并居中。
   */
  let _lastActiveUid = "";
  function lastActiveNode() {
    // 选中列表被清掉时（重渲染/主题切换/setData）兜底：用最近一次点选的节点，
    // uid 仍存在于当前树才用（节点被删则放弃）
    if (!_lastActiveUid || !_mindMap || !_mindMap.renderer) return null;
    return findNodeByUid(_mindMap.renderer.root, _lastActiveUid);
  }
  function flipBackToCanvas() {
    const ae = document.activeElement;
    if (ae && ae.closest && ae.closest("#ai-panel")) ae.blur();
    const node = activeNode() || lastActiveNode();
    if (node) {
      // 选中列表被外部清空时顺手恢复选中，用户心算的「当前节点」不会丢
      if (!activeNode()) { try { _mindMap.renderer.addNodeToActiveList(node, true); } catch (_) {} }
      try { _mindMap.renderer.moveNodeToCenter(node); } catch (_) {}
    }
  }
  function installEscBackToCanvas(mindMap) {
    mindMap.on("node_active", (node, list) => {
      const n = (list && list[0]) || node;
      const uid = n && n.nodeData && n.nodeData.data && n.nodeData.data.uid;
      if (uid) _lastActiveUid = uid;
    });
    // 点画布空白 = 主动取消选中，同时忘掉上次选中（避免 Esc 把老节点又选回来）
    mindMap.on("draw_click", () => { _lastActiveUid = ""; });
    document.addEventListener("keydown", (e) => {
      // 中文输入法组合中 Esc 是用来取消组合的（此时 key 可能是 Process/Unidentified，
      // keyCode 229 且 isComposing=true）——绝不能抢，否则打字取消拼音就跳出输入框
      if (e.isComposing) return;
      const isEsc = e.key === "Escape" || e.keyCode === 27 || e.code === "Escape";
      if (!isEsc) return;
      const panel = document.getElementById("ai-panel");
      if (!panel || panel.classList.contains("hidden")) return;
      const inChatInput = e.target && e.target.closest && e.target.closest("#ai-input");
      if (inChatInput) {
        // AI 输入框里：首按 Esc 先取消未发送的消息引用，再按回到画布
        if (_pendingQuote) { e.preventDefault(); e.stopPropagation(); clearQuote(); return; }
      } else {
        const tag = (e.target.tagName || "").toLowerCase();
        if (tag === "input" || tag === "textarea") return;
      }
      const ae = document.activeElement;
      // 正在双击编辑节点文字时不抢
      if (ae && ae.closest && ae.closest(".smm-richtext-node-edit-wrap, .smm-node-edit-wrap")) return;
      e.preventDefault();
      e.stopPropagation();
      flipBackToCanvas();
    });
  }

  /* ── 节点引用 chip ── */
  // chip 是脚本 appendChild 插进来的 DOM，浏览器的原生撤销栈不记录它 →
  // 插入后按 Ctrl+Z 没反应。这里自己维护插入栈：Ctrl+Z 按 LIFO 删掉最近插入的
  // chip（连带插入时的分隔空格）；插入后用户又在输入框打过字则让位给浏览器原生
  // 撤销（先撤字，再撤 chip），避免「想撤字结果 chip 飞了」。
  const _chipUndo = [];
  function inputTypedText() {
    const input = document.getElementById("ai-input");
    if (!input) return "";
    let t = "";
    input.childNodes.forEach((node) => {
      if (node.nodeType === Node.TEXT_NODE) t += node.textContent;
      else if (!(node.classList && node.classList.contains("ai-quote-chip"))) t += (node.textContent || "");
    });
    return t.replace(/\s+/g, " ").trim();
  }
  // ── 输入框内容统一为纯文本 ──
  // 发送时 collectInputMessage 只取 textContent（富文本样式全丢），但 contenteditable
  // 默认会把外部粘贴的 HTML（字体/颜色/加粗/列表/链接）原样存进来 → 输入框显示原格式、
  // 发出去变统一格式。这里在入口拍平：只取 text/plain，按纯文本插入；
  // 换行靠 CSS `white-space: pre-wrap` 保留（文本节点里的 \n 直接生效）。
  function insertPlainTextAtCursor(text) {
    const input = document.getElementById("ai-input");
    if (!input || !text) return false;
    const sel = window.getSelection();
    if (!sel || !sel.rangeCount) return false;
    const range = sel.getRangeAt(0);
    if (!input.contains(range.startContainer)) return false;
    range.deleteContents();
    const node = document.createTextNode(text);
    range.insertNode(node);
    range.setStartAfter(node);
    range.collapse(true);
    sel.removeAllRanges();
    sel.addRange(range);
    return true;
  }
  // HTML → 纯文本：保留块级结构（段落/列表/表格行/代码块），丢掉所有样式。
  // 直接用 text/plain 不够：浏览器序列化时会把 <li>/<p> 揉成一行，粘贴后挤成一堆。
  const _PLAIN_BLOCK = new Set(["P", "DIV", "SECTION", "ARTICLE", "HEADER", "FOOTER", "MAIN",
    "ASIDE", "BLOCKQUOTE", "PRE", "H1", "H2", "H3", "H4", "H5", "H6", "UL", "OL",
    "TABLE", "TR", "HR", "FIGURE", "FIGCAPTION", "DL", "DT", "DD"]);
  function htmlToPlainText(html) {
    if (!html) return "";
    let doc;
    try { doc = new DOMParser().parseFromString(html, "text/html"); } catch (_) { return ""; }
    let out = "";
    function walk(node) {
      node.childNodes.forEach((n) => {
        if (n.nodeType === Node.TEXT_NODE) { out += n.textContent; return; }
        if (n.nodeType !== Node.ELEMENT_NODE) return;
        const tag = n.tagName;
        if (tag === "BR") { out += "\n"; return; }
        if (tag === "LI") { out += "\n- "; walk(n); out += "\n"; return; }
        if (tag === "TD" || tag === "TH") { walk(n); out += " | "; return; }
        if (_PLAIN_BLOCK.has(tag)) { out += "\n"; walk(n); out += "\n"; return; }
        walk(n); // inline：直接取文本
      });
    }
    walk(doc.body || doc);
    return out
      .replace(/\u00a0/g, " ")
      .replace(/[ \t]+\n/g, "\n")
      .replace(/\n{3,}/g, "\n\n")
      .replace(/^\n+|\n+$/g, "");
  }
  function onInputPaste(e) {
    const cd = e.clipboardData || window.clipboardData;
    if (!cd) return;
    const html = cd.getData("text/html") || "";
    // 纯图片/文件粘贴：输入框不支持，直接吞掉（否则会插一堆带样式的 HTML）
    e.preventDefault();
    // 优先解析 HTML（能保住段落/列表/表格行结构），没有或解析为空则退回 text/plain
    const text = htmlToPlainText(html) || (cd.getData("text/plain") || "");
    if (text) insertPlainTextAtCursor(text);
  }
  function onInputDrop(e) {
    const dt = e.dataTransfer;
    if (!dt) return;
    const text = htmlToPlainText(dt.getData("text/html") || "") || (dt.getData("text/plain") || "");
    e.preventDefault();
    if (!text) return;
    // 拖放：把插入点定位到鼠标位置（不支持 caretRangeFromPoint 的浏览器就退回光标处）
    if (document.caretRangeFromPoint) {
      const r = document.caretRangeFromPoint(e.clientX, e.clientY);
      if (r) {
        const sel = window.getSelection();
        sel.removeAllRanges();
        sel.addRange(r);
      }
    }
    insertPlainTextAtCursor(text);
  }
  function undoQuoteChip() {
    while (_chipUndo.length) {
      const rec = _chipUndo[_chipUndo.length - 1];
      if (!rec.chip.isConnected) { _chipUndo.pop(); continue; }
      if (inputTypedText() !== rec.typedText) return false; // 插入后打过字 → 交给原生撤销
      rec.chip.remove();
      if (rec.space && rec.space.isConnected && !rec.space.textContent.trim()) rec.space.remove();
      _chipUndo.pop();
      return true;
    }
    return false;
  }
  // 光标移到最后（chip 之后）：insertQuoteChip 里 focus() 会把光标放在内容开头（chip 之前），
  // 用户接着打字就会打到引用前面，必须显式把选区移到末尾
  function placeCaretAtEnd(el) {
    try {
      const range = document.createRange();
      range.selectNodeContents(el);
      range.collapse(false);
      const sel = window.getSelection();
      sel.removeAllRanges();
      sel.addRange(range);
    } catch (_) {}
  }
  function insertQuoteChip(uid, text, note) {
    const input = document.getElementById("ai-input");
    // 先聚焦再插入，插入完再把光标放到末尾（chip 之后）
    input.focus();
    const chip = document.createElement("span");
    chip.className = "ai-quote-chip";
    chip.contentEditable = "false";
    chip.dataset.uid = uid;
    chip.dataset.fullText = text;
    chip.dataset.note = note || "";
    const label = text.length > 20 ? text.slice(0, 20) + "…" : text;
    chip.innerHTML = "<span>📎 " + esc(label) + '</span><span class="x">✕</span>';
    const space = document.createTextNode(" ");
    chip.querySelector(".x").addEventListener("click", (ev) => {
      // ✕ 手工删时连带清掉插入时的分隔空格，别在输入框里留孤儿空格
      ev.stopPropagation();
      chip.remove();
      if (space.isConnected && !space.textContent.trim()) space.remove();
    });
    chip.addEventListener("click", () => focusNode(uid));
    input.appendChild(chip);
    input.appendChild(space);
    _chipUndo.push({ chip, space, typedText: inputTypedText() });
    // 立即 + 下一帧各放一次：先聚焦时库/浏览器可能异步重置选区
    placeCaretAtEnd(input);
    requestAnimationFrame(() => placeCaretAtEnd(input));
  }
  function focusNode(uid) {
    if (!_mindMap) return;
    const target = findNodeByUid(_mindMap.renderer.root, uid);
    if (target) {
      _mindMap.renderer.clearActiveNode();
      _mindMap.renderer.addNodeToActiveList(target, true);
      // 选中后把节点居中到画布中心（保持当前缩放级别）
      try { _mindMap.renderer.moveNodeToCenter(target); } catch (_) {}
    }
  }
  // 焦点还给画布：焦点/选区留在 AI 面板或页面其他元素（顶栏按钮等）时，
  // 画布快捷键（方向键等）会被 customCheckEnableShortcut 屏蔽，必须移走才能键盘导航
  // 最近改动批次包围盒呼吸动画：切 session 对焦后提示『agent 上次改了这里』
  let _focusBoxEl = null, _focusBoxTimer = null;
  function showFocusBox(uids) {
    clearTimeout(_focusBoxTimer);
    if (_focusBoxEl) { _focusBoxEl.remove(); _focusBoxEl = null; }
    if (!_mindMap || !uids || !uids.length) return;
    const draw = _mindMap.draw;
    if (!draw || !draw.rect) return;
    const nodes = uids.map((u) => findNodeByUid(_mindMap.renderer.root, u)).filter(Boolean);
    if (!nodes.length) return;
    // 合并节点外接矩形（draw 坐标系，自动跟随平移/缩放）
    let minL = Infinity, minT = Infinity, maxR = -Infinity, maxB = -Infinity;
    nodes.forEach((n) => {
      minL = Math.min(minL, n.left); minT = Math.min(minT, n.top);
      maxR = Math.max(maxR, n.left + n.width); maxB = Math.max(maxB, n.top + n.height);
    });
    if (!isFinite(minL)) return;
    const pad = 14;
    _focusBoxEl = draw.rect(maxR - minL + pad * 2, maxB - minT + pad * 2)
      .move(minL - pad, minT - pad)
      .radius(10)
      .fill("none")
      .stroke({ color: "#409eff", width: 2, opacity: 0.9, dasharray: "6 5" })
      .addClass("ai-focus-box");
    if (_focusBoxEl.node) _focusBoxEl.node.setAttribute("pointer-events", "none");
    _focusBoxTimer = setTimeout(() => {
      if (_focusBoxEl) { _focusBoxEl.remove(); _focusBoxEl = null; }
    }, 3600);
  }

  function blurPanelFocus() {
    const ae = document.activeElement;
    if (!ae || ae === document.body || ae === document.documentElement) return;
    // 不打断 ssm 节点文本编辑（contenteditable 且不在 AI 面板内，如节点编辑框）
    if (ae.isContentEditable && (!ae.closest || !ae.closest("#ai-panel"))) return;
    if (typeof ae.blur === "function") ae.blur();
    // 残留的文本选区同样会被守卫判定为“面板内/非画布”，一并清掉
    try {
      const sel = window.getSelection();
      if (sel && sel.rangeCount > 0 && !sel.isCollapsed) sel.removeAllRanges();
    } catch (_) {}
  }
  function focusBranchNode() {
    // 点击 header 左上角分支标签：聚焦到当前分支根节点（root agent 无分支，忽略）
    if (!_currentBranch || !_mindMap) return;
    focusNode(_currentBranch);
  }
  function findNodeByUid(node, uid) {
    if (!node) return null;
    if (node.nodeData && node.nodeData.data && node.nodeData.data.uid === uid) return node;
    const children = node.children || [];
    for (const c of children) {
      const r = findNodeByUid(c, uid);
      if (r) return r;
    }
    return null;
  }

  /* ── 节点求助（Ctrl+J / 全局按钮）── */
  function activeNode() {
    if (!_mindMap) return null;
    const list = _mindMap.renderer.activeNodeList || [];
    return list.length ? list[0] : null;
  }
  function stripHtml(t) {
    if (!t) return "";
    try {
      return (new DOMParser().parseFromString(String(t), "text/html").body.textContent || "").trim();
    } catch (e) {
      return String(t).replace(/<[^>]*>/g, "").trim();
    }
  }
  function nodeAssist() {
    const node = activeNode();
    if (!node) {
      // 无选中节点：打开面板并直接聚焦输入框（双向导航：随时按 Ctrl+J 回到输入框），
      // 同时明确提示——否则用户以为"引用"没生效（实际是选中状态丢了/没选中）
      openPanelFlash();
      document.getElementById("ai-input").focus();
      toast(t("nodeAssistNoSelection"));
      return;
    }
    const uid = node.nodeData.data.uid || "";
    const text = stripHtml(node.nodeData.data.text);
    const note = stripHtml(node.nodeData.data.note || "");
    openPanelFlash();
    insertQuoteChip(uid, text, note);
    document.getElementById("ai-input").focus();
  }

  /* ── 背景信息 ── */
  /* ── 交互偏好（本地开关，只影响 UI，不写进脑图文件）──
   * 这几个功能偏重度使用：默认全关，用户在设置 → 偏好里自己打开。
   * 存 localStorage，换机器/换浏览器各管各的。 */
  const PREF = {
    stats: { key: "comind_pref_stats", def: false },
    handle: { key: "comind_pref_handle", def: false },
    nodecopy: { key: "comind_pref_nodecopy", def: true },
  };
  function prefGet(name) {
    const cfg = PREF[name];
    if (!cfg) return false;
    try {
      const v = localStorage.getItem(cfg.key);
      return v === null ? cfg.def : v === "1";
    } catch (_) { return cfg.def; }
  }
  function prefSet(name, val) {
    const cfg = PREF[name];
    if (!cfg) return;
    try { localStorage.setItem(cfg.key, val ? "1" : "0"); } catch (_) {}
    applyPrefs();
  }
  function applyPrefs() {
    // 用量条：用 body 类控制显隐
    document.body.classList.toggle("comind-no-stats", !prefGet("stats"));
    // 分支标签里的 @短码
    loadAgentLabel();
    // 右键菜单复制项：installNodeContextMenu 里每次注入前读一次偏好
  }
  function syncPrefCheckboxes() {
    const map = { "ai-pref-stats": "stats", "ai-pref-handle": "handle", "ai-pref-nodecopy": "nodecopy" };
    Object.keys(map).forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.checked = prefGet(map[id]);
    });
  }

  /* ── 深色模式（对齐 VSCode 风格）──
   * UI 部分：CoMind 上游早就预留了 localConfig.isDark，十多个 Vue 组件都有 &.isDark
   * 样式（右键菜单、导航器、设置面板…），只是没给入口。这里补开关：
   * commit 一下 Vuex，整站 UI 跟着变；同时给画布套深色主题。
   */
  const DARK_THEME = {
    backgroundColor: "#1e1e1e",
    lineColor: "#4d4d4d",
    root: { fillColor: "#0e639c", color: "#ffffff", borderColor: "#0e639c" },
    second: { fillColor: "#252526", color: "#d4d4d4", borderColor: "#0e639c" },
    node: { fillColor: "#252526", color: "#d4d4d4", borderColor: "#3c3c3c" },
    generalization: { fillColor: "#252526", color: "#d4d4d4", borderColor: "#3c3c3c" },
  };
  let _lightThemeBackup = null;
  function deepMerge(base, over) {
    const out = Object.assign({}, base || {});
    Object.keys(over || {}).forEach((k) => {
      const v = over[k];
      if (v && typeof v === "object" && !Array.isArray(v)) {
        out[k] = deepMerge((base || {})[k], v);
      } else {
        out[k] = v;
      }
    });
    return out;
  }
  function appStore() {
    const appEl = document.getElementById("app");
    const root = appEl && appEl.__vue__;
    return (root && root.$store) || null;
  }
  function applyCanvasDark(dark) {
    if (!_mindMap || !_mindMap.setThemeConfig) return;
    try {
      // 关键：备份必须用「完整合并后的主题」_mindMap.themeConfig，
      // 不能用 getCustomThemeConfig()——它只返回用户自定义的覆盖项（通常是空 {}），
      // 拿它当备份再 setThemeConfig 会把 fontSize/padding/shape/margin 等全部冲掉，
      // 表现就是「深色切回浅色后节点颜色/字号不对」。
      const full = _mindMap.themeConfig;
      if (!full) return;
      if (dark) {
        if (!_lightThemeBackup) _lightThemeBackup = JSON.parse(JSON.stringify(full));
        _mindMap.setThemeConfig(deepMerge(_lightThemeBackup, DARK_THEME));
      } else if (_lightThemeBackup) {
        _mindMap.setThemeConfig(_lightThemeBackup);
        _lightThemeBackup = null;
      }
    } catch (e) {
      console.warn("[comind] 画布深色主题切换失败", e);
    }
  }
  function renderDarkButton(dark) {
    const btn = document.getElementById("ai-dark");
    if (!btn) return;
    btn.textContent = dark ? "☀️" : "🌙";
    btn.classList.toggle("ai-dark-on", !!dark);
    btn.title = t("darkMode") + (dark ? " ✓" : "");
  }
  function syncRootDarkClass(dark) {
    // AI 面板是挂在 body 下的独立 DOM，拿不到 Vue 组件的 .isDark 类，
    // 用 <html> 上的根类驱动自己的深色皮肤
    document.documentElement.classList.toggle("comind-dark", !!dark);
  }
  function toggleDarkMode() {
    const store = appStore();
    if (!store) { toast(t("darkMode") + " ✗"); return; }
    const next = !store.state.localConfig.isDark;
    // commit 会走 storeLocalConfig 持久化到当前脑图文件 → 下次打开保持
    store.commit("setLocalConfig", { isDark: next });
    applyCanvasDark(next);
    renderDarkButton(next);
    syncRootDarkClass(next);
    toast(next ? t("darkOn") : t("darkOff"));
  }
  // 页面加载时同步：文件里存的是深色就直接用深色
  function syncDarkState() {
    const store = appStore();
    if (!store) return;
    const dark = !!store.state.localConfig.isDark;
    renderDarkButton(dark);
    syncRootDarkClass(dark);
    if (dark) applyCanvasDark(true);
  }

  function openBg() {
    const drawer = document.getElementById("ai-bg-drawer");
    drawer.classList.remove("hidden");
    fetch("/api/background?name=" + encodeURIComponent(mapKey()))
      .then((r) => r.json())
      .then((d) => { document.getElementById("ai-bg-text").value = d.content || ""; })
      .catch(() => {});
  }
  function closeBg() {
    document.getElementById("ai-bg-drawer").classList.add("hidden");
  }
  function saveBg() {
    const content = document.getElementById("ai-bg-text").value;
    fetch("/api/background?name=" + encodeURIComponent(mapKey()), {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ content }),
    }).then(() => closeBg()).catch(() => {});
  }

  /* ── 模型设置（key 管理）── */
  const KEY_PROVIDERS = [
    { id: "deepseek", name: "🔵 DeepSeek", placeholder: "" },
    { id: "moonshotai-cn", name: "🟣 Moonshot (Kimi)", placeholder: "" },
    { id: "anthropic", name: "🟠 Anthropic (Claude)", placeholder: "sk-ant-…" },
    { id: "openai", name: "🟢 OpenAI", placeholder: "sk-…" },
    { id: "google", name: "🔴 Google (Gemini)", placeholder: "AI…" },
    { id: "xai", name: "⚡ xAI (Grok)", placeholder: "xai-…" },
    { id: "openrouter", name: "🌐 OpenRouter", placeholder: "sk-or-…" },
    { id: "mistral", name: "🔷 Mistral", placeholder: "" },
    { id: "groq", name: "🟡 Groq", placeholder: "gsk_…" },
    { id: "fireworks", name: "🔥 Fireworks", placeholder: "" },
    { id: "together", name: "🤝 Together AI", placeholder: "" },
    { id: "kimi-coding", name: "🌙 Kimi for Coding", placeholder: "" },
    { id: "awsomeai", name: "🚀 AwesomeAI (Claude)", placeholder: "sk-…" },
    { id: "ark", name: "🗻 方舟 Ark (Agent Plan)", placeholder: "ark-…" },
  ];
  /* ── 交互偏好 ── */
  const PREF_FOLLOW_BRANCH = "comind_pref_follow_branch";
  function prefFollowBranch() {
    try { return localStorage.getItem(PREF_FOLLOW_BRANCH) !== "0"; } catch (_) { return true; }
  }
  function savePrefFollowBranch(on) {
    try { localStorage.setItem(PREF_FOLLOW_BRANCH, on ? "1" : "0"); } catch (_) {}
  }
  function applyPrefFollowUI() {
    const cb = document.getElementById("ai-pref-follow");
    if (cb) cb.checked = prefFollowBranch();
  }
  // 记忆设置抽屉各折叠组的展开状态，重开面板保持
  function saveSettingsGroupStates() {
    document.querySelectorAll("#ai-settings-drawer details").forEach((d, i) => {
      try { localStorage.setItem("comind_settings_group_" + i, d.open ? "1" : "0"); } catch (_) {}
    });
  }
  function restoreSettingsGroupStates() {
    document.querySelectorAll("#ai-settings-drawer details").forEach((d, i) => {
      try {
        const v = localStorage.getItem("comind_settings_group_" + i);
        if (v !== null) d.open = v === "1";
      } catch (_) {}
    });
  }

  function openSettings(focusProvider) {
    syncPrefCheckboxes();   // 每次打开都把 checkbox 与 localStorage 对齐
    const drawer = document.getElementById("ai-settings-drawer");
    drawer.classList.remove("hidden");
    restoreSettingsGroupStates();
    applyPrefFollowUI();
    const list = document.getElementById("ai-keys-list");
    list.innerHTML = '<div class="ai-keys-loading">' + t("loading") + '</div>';
    fetch("/api/keys").then((r) => r.json()).then((d) => {
      const cfg = d.configured || {};
      const masks = d.masks || {};
      list.innerHTML = "";
      KEY_PROVIDERS.forEach((p) => {
        const ok = !!cfg[p.id];
        const row = document.createElement("div");
        row.className = "ai-key-row";
        row.innerHTML =
          '<div class="ai-key-head"><span>' + p.name + "</span>" +
          '<span class="ai-key-badge' + (ok ? " on" : "") + '">' + (ok ? t("configured") : t("notConfigured")) + "</span></div>" +
          '<div class="ai-key-body">' +
          '<div class="ai-key-line"><input type="password" class="ai-key-input" placeholder="' +
          (ok && masks[p.id] ? t("keySavedMask", { mask: masks[p.id] }) : (p.placeholder || t("pasteKey"))) +
          '" data-provider="' + p.id + '" autocomplete="off" spellcheck="false" data-mask="' + (masks[p.id] || "") + '">' +
          '<button type="button" class="ai-key-eye" data-provider="' + p.id + '" title="' + t("showHide") + '">👁</button></div>' +
          '<div class="ai-key-actions">' +
          '<button type="button" class="ai-key-btn save" data-provider="' + p.id + '">' + t("save") + '</button>' +
          (ok ? '<button type="button" class="ai-key-btn clear" data-provider="' + p.id + '">' + t("clear") + '</button>' : "") +
          '</div></div>';
        list.appendChild(row);
      });
      // 从 Provider 下拉引导进入时，滚动到对应 provider 的 key 输入框并聚焦
      if (focusProvider) {
        const inp = list.querySelector('.ai-key-input[data-provider="' + focusProvider + '"]');
        if (inp) {
          inp.scrollIntoView({ block: "center" });
          inp.focus();
        }
      }
    }).catch(() => {
      list.innerHTML = '<div class="ai-keys-loading">' + t("loadFailed") + '</div>';
    });
  }
  function closeSettings() {
    document.getElementById("ai-settings-drawer").classList.add("hidden");
  }
  function onKeysListClick(e) {
    const eyeBtn = e.target.closest(".ai-key-eye");
    if (eyeBtn) {
      const pv = eyeBtn.dataset.provider;
      const inp = document.querySelector('.ai-key-input[data-provider="' + pv + '"]');
      const show = inp.type === "password";
      inp.type = show ? "text" : "password";
      eyeBtn.textContent = show ? "🙈" : "👁";
      return;
    }
    const saveBtn = e.target.closest(".ai-key-btn.save");
    const clearBtn = e.target.closest(".ai-key-btn.clear");
    if (!saveBtn && !clearBtn) return;
    const prov = (saveBtn || clearBtn).dataset.provider;
    const input = document.querySelector('.ai-key-input[data-provider="' + prov + '"]');
    const isClear = !!clearBtn;
    const key = isClear ? null : (input ? input.value.trim() : "");
    if (!isClear && !key) { toast(t("keyRequired")); return; }
    const name = KEY_PROVIDERS.find((p) => p.id === prov) || {};
    fetch("/api/keys", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ provider: prov, key: key }),
    }).then((r) => {
      if (!r.ok) return r.json().then((d) => { throw new Error((d && d.detail) || t("saveFailed")); });
      toast(isClear ? t("clearedKey", { name: name.name || prov }) : t("savedKey"));
      openSettings(); // 刷新状态徽章
      loadModels();   // 同步刷新工具栏 Provider/Model 下拉列表
    }).catch((err) => toast(t("saveFailed") + ": " + (err && err.message ? err.message : "")));
  }

  let _toastTimer = null;
  function toast(msg) {
    let el = document.getElementById("ai-toast");
    if (!el) {
      el = document.createElement("div");
      el.id = "ai-toast"; el.className = "ai-toast";
      document.body.appendChild(el);
    }
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(_toastTimer);
    _toastTimer = setTimeout(function () { el.classList.remove("show"); }, 2500);
  }

  /* ── 模型切换 ── */
  let _modelGroups = {};
  let _providerConfigured = {};
  let _runtimeHealth = null;
  function loadModels() {
    const psel = document.getElementById("ai-provider");
    const sel = document.getElementById("ai-model");
    // 与「模型设置」key 配置联动：已配置的 provider 在前，未配置的带 ⚠️ 标记
    // （点击未配置项会引导去「模型设置」填 key）
    Promise.all([
      fetch(api("models")).then((r) => r.json()),
      fetch("/api/keys").then((r) => r.json()).catch(() => ({})),
      fetch("/api/health").then((r) => r.json()).catch(() => ({})),
    ]).then(([d, keys, health]) => {
      const groups = {};
      (d.models || []).forEach((m) => {
        (groups[m.provider] = groups[m.provider] || []).push(m);
      });
      _modelGroups = groups;
      _runtimeHealth = health || null;
      const configured = (keys && keys.configured) || {};
      _providerConfigured = configured;
      const allProvs = Object.keys(groups).sort();
      const provs = allProvs.filter((p) => configured[p]).concat(allProvs.filter((p) => !configured[p]));
      const curProv = (d.current && d.current.provider) || "";
      psel.innerHTML = "";
      provs.forEach((prov) => {
        const opt = document.createElement("option");
        opt.value = prov;
        opt.textContent = configured[prov] ? prov : prov + " ⚠️" + t("noKey");
        psel.appendChild(opt);
      });
      psel.value = (curProv && provs.indexOf(curProv) >= 0) ? curProv : (provs[0] || "");
      // 全部未配置（pi 无模型可返回）时：区分「key 未配置」vs「AI 运行时异常」
      if (!provs.length) {
        const opt = document.createElement("option");
        if (health && health.ok === false) {
          // AI 运行时不可用（node 过旧 / pi 崩溃等）——不能引导用户去填 key，会误导
          opt.value = "__runtime__";
          opt.textContent = "⚠️ " + t("runtimeError");
        } else {
          opt.value = "__config__";
          opt.textContent = "⚠️ " + t("configKeyHint");
        }
        psel.appendChild(opt);
        psel.value = opt.value;
      }
      renderModelOptions(psel.value);
      if (d.current && d.current.id) {
        sel.value = d.current.provider + "|" + d.current.id;
      }
      // 加载思考等级（含锁定状态）
      setThinkingLock(d.thinkingLock);
      loadThinkingLevels(d.thinkingLevel || "max");
      loadSessionStats();
    }).catch(() => {});
  }
  function renderModelOptions(prov) {
    const sel = document.getElementById("ai-model");
    const models = _modelGroups[prov] || [];
    sel.innerHTML = "";
    models.forEach((m) => {
      const opt = document.createElement("option");
      opt.value = m.provider + "|" + m.id;
      opt.textContent = m.id;
      sel.appendChild(opt);
    });
  }
  function onProviderChange() {
    const psel = document.getElementById("ai-provider");
    const prov = psel.value;
    if (!prov) return;
    // 引导项：去「模型设置」配置 key
    if (prov === "__config__") {
      openSettings();
      return;
    }
    // 运行时异常引导：显示具体错误 + 日志命令，不引导填 key
    if (prov === "__runtime__") {
      const err = (_runtimeHealth && _runtimeHealth.error) || "pi 不可用";
      toast(t("runtimeErrorHint", { err }));
      return;
    }
    // 未配置 key 的 provider：引导去「模型设置」填 key，不切换模型
    if (!_providerConfigured[prov]) {
      const meta = KEY_PROVIDERS.find((p) => p.id === prov) || {};
      toast(t("noKeyTip", { name: meta.name || prov }));
      openSettings(prov);
      return;
    }
    renderModelOptions(prov);
    const sel = document.getElementById("ai-model");
    // 切 Provider 即提交该 Provider 的默认（第一个）模型，用户可在模型下拉微调
    if (sel.options.length > 0) {
      sel.selectedIndex = 0;
      onModelChange();
    }
  }
  /* ── 思考等级锁定 ──
     锁 = 把当前等级存成全局默认值：之后所有新建脑图 / 新分支会话 / 重启后重建的
     会话，spawn pi 时都用这个等级（服务端 --thinking）。锁定期间切换等级会同步
     更新默认值（一次操作即可改默认，不用先解锁）。 */
  let _thinkingLock = { locked: false, level: "" };
  function lockBtn() { return document.getElementById("ai-thinking-lock"); }
  function renderThinkingLock() {
    const btn = lockBtn();
    if (!btn) return;
    btn.textContent = _thinkingLock.locked ? "🔒" : "🔓";
    btn.classList.toggle("locked", !!_thinkingLock.locked);
    btn.title = _thinkingLock.locked
      ? t("thinkingLocked", { level: _thinkingLock.level })
      : t("thinkingLockHint");
  }
  function setThinkingLock(d) {
    if (!d) return;
    _thinkingLock = { locked: !!d.locked, level: d.level || "" };
    renderThinkingLock();
  }
  function postThinkingLock(locked, level) {
    return fetch(api("thinking_lock"), {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ locked: locked, level: level || "" }),
    }).then((r) => { if (!r.ok) throw new Error("lock failed"); return r.json(); })
      .then((d) => { setThinkingLock(d); return d; });
  }
  function onThinkingLockClick() {
    const sel = document.getElementById("ai-thinking");
    const level = (sel && sel.value) || _thinkingLock.level;
    const next = !_thinkingLock.locked;
    postThinkingLock(next, level).then((d) => {
      if (next) toast(t("thinkingLocked", { level: d.level || level }));
      else toast(t("thinkingUnlocked"));
    }).catch(() => toast(t("saveFailed")));
  }

  // ── 会话用量（tokens / 费用 / 上下文占用）──
  // pi 1.x get_session_stats：一次拿到全量累计，面板底部常驻显示。
  // 上下文 >=80% 变红——给用户一个"该开新会话"的信号，不用等到弹出压缩。
  function fmtTokens(n) {
    n = Number(n) || 0;
    if (n >= 1e6) return (n / 1e6).toFixed(1) + "M";
    if (n >= 1e3) return (n / 1e3).toFixed(n >= 1e4 ? 0 : 1) + "k";
    return String(n);
  }
  function fmtCost(c) {
    return "$" + (c < 1 ? c.toFixed(4) : c.toFixed(2));
  }
  function tokenParts(tk, opts) {
    const o = opts || {};
    const parts = ["↑ " + fmtTokens(tk.input), "↓ " + fmtTokens(tk.output)];
    if (tk.cacheRead && !o.hideCache) parts.push("💾 " + fmtTokens(tk.cacheRead));
    // 总计 = 输入 + 输出 + 缓存读（pi 的 totalTokens）——即 DeepSeek 后台看到的那个总量
    if (tk.total) parts.push(t("statsTotal") + " " + fmtTokens(tk.total));
    return parts;
  }
  // 左侧：当前分支 agent 的会话用量 + 上下文水位
  function renderStats(d) {
    const el = document.getElementById("ai-stats");
    if (!el) return;
    const tk = (d && d.tokens) || null;
    if (!tk || !(tk.total || tk.input || tk.output)) {
      el.classList.add("hidden");
      el.textContent = "";
      el.classList.remove("warn");
      return;
    }
    const cu = (d && d.contextUsage) || {};
    const parts = tokenParts(tk);
    if (typeof d.cost === "number" && d.cost > 0) parts.push(fmtCost(d.cost));
    if (cu.percent != null) {
      // pi 返回原始浮点（29.635299999999997），固定显示两位小数
      parts.push(t("statsContext") + " " + Number(cu.percent).toFixed(2) + "%");
    }
    el.textContent = parts.join("  ·  ");
    el.classList.remove("hidden");
    // 上下文吃满前给信号：>=80% 变红，提醒开新会话或压缩
    el.classList.toggle("warn", (cu.percent || 0) >= 80);
  }
  // 右侧：整张脑图所有分支的累计用量（切分支不会变）
  function renderMapStats(d) {
    const el = document.getElementById("ai-stats-total");
    if (!el) return;
    const tk = (d && d.tokens) || null;
    if (!tk || !(tk.total || tk.input || tk.output)) {
      el.classList.add("hidden");
      el.textContent = "";
      return;
    }
    const parts = tokenParts(tk, { hideCache: true });
    if (typeof d.cost === "number" && d.cost > 0) parts.push(fmtCost(d.cost));
    el.textContent = t("statsMapLabel") + " " + parts.join(" · ");
    el.classList.remove("hidden");
  }
  function loadSessionStats() {
    if (!document.getElementById("ai-stats")) return;
    const ep = _viewEpoch;
    fetch(api("stats")).then((r) => r.json()).then((d) => {
      if (ep === _viewEpoch) renderStats(d);
    }).catch(() => {});
    // 整图汇总不带 branch（后端按 map 累加所有分支）
    fetch("/api/chat/" + encodeURIComponent(mapKey()) + "/stats_map")
      .then((r) => r.json()).then((d) => {
        if (ep === _viewEpoch) renderMapStats(d);
      }).catch(() => {});
  }
  function loadThinkingLevels(currentLevel) {
    const sel = document.getElementById("ai-thinking");
    const btn = lockBtn();
    fetch(api("thinking_levels")).then((r) => r.json()).then((d) => {
      const levels = d.levels || [];
      sel.innerHTML = "";
      if (!levels.length) {
        // 模型不支持 thinking，隐藏下拉框与锁定按钮
        sel.style.display = "none";
        if (btn) btn.style.display = "none";
        return;
      }
      sel.style.display = "";
      if (btn) btn.style.display = "";
      levels.forEach((lv) => {
        const opt = document.createElement("option");
        opt.value = lv;
        opt.textContent = lv;
        sel.appendChild(opt);
      });
      // 当前等级可能不被当前模型支持（如锁定了 Claude 的 xhigh 后切到别的模型）
      // ——按 当前 → 锁定 → 最高 依次回退，避免下拉框空白
      sel.value = levels.indexOf(currentLevel) >= 0 ? currentLevel
        : (_thinkingLock.locked && levels.indexOf(_thinkingLock.level) >= 0) ? _thinkingLock.level
        : (levels[levels.length - 1] || "max");
    }).catch(() => {
      sel.style.display = "none";
      if (btn) btn.style.display = "none";
    });
  }
  function onModelChange() {
    const sel = document.getElementById("ai-model");
    const parts = sel.value.split("|");
    if (parts.length !== 2) return;
    const status = document.getElementById("ai-status");
    status.textContent = t("switchingModel");
    fetch(api("model"), {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ provider: parts[0], model_id: parts[1] }),
    }).then((r) => {
      status.textContent = r.ok ? "" : t("switchFailed");
      // 换模型后重新拉服务端状态（模型/思考等级/锁定）——pi 会按新模型能力钳制等级，
      // 只有 get_state 是权威值，本地猜测（"max"）会与实际不符
      loadModels();
    }).catch(() => { status.textContent = t("switchFailed"); });
  }
  function onThinkingChange() {
    const sel = document.getElementById("ai-thinking");
    const level = sel.value;
    if (!level) return;
    fetch(api("thinking_level"), {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ level: level }),
    }).catch(() => {});
    // 锁定中改等级 = 改全局默认值（否则新脑图还是旧锁定等级）
    if (_thinkingLock.locked) postThinkingLock(true, level).catch(() => {});
  }

  /* ── 初始化 ── */
  // AI 面板内（焦点或选区）禁止画布快捷键劫持：Ctrl+C/V/X 等走浏览器默认，
  // 否则选中聊天消息文本复制时会被 KeyCommand 当成画布复制拦截
  function installShortcutGuard(mindMap) {
    if (!mindMap || !mindMap.opt || !mindMap.editNodeClassList) return;
    mindMap.opt.customCheckEnableShortcut = function (e) {
      var ae = document.activeElement;
      if (ae && ae.closest && ae.closest("#ai-panel")) return false;
      var sel = window.getSelection();
      if (sel && sel.rangeCount > 0 && !sel.isCollapsed && sel.anchorNode) {
        var el = sel.anchorNode.nodeType === 3 ? sel.anchorNode.parentElement : sel.anchorNode;
        if (el && el.closest && el.closest("#ai-panel")) return false;
      }
      if (e.target === document.body) return true;
      for (var i = 0; i < mindMap.editNodeClassList.length; i++) {
        var cur = mindMap.editNodeClassList[i];
        if (e.target.classList && e.target.classList.contains(cur)) return true;
      }
      return false;
    };
  }

  /* ── 节点编辑避让 AI 面板 ──
   * 设置 reservedPadding 回调：每次节点进入编辑状态时，
   * checkNodeOuter 调用此函数获取面板遮挡区域，自动平移画布让编辑框不被面板挡住。
   * 函数形式（非静态值）：面板可拖拽/缩放，位置运行时变化。
   */
  function installReservedPadding(mindMap) {
    if (!mindMap || !mindMap.opt) return;
    const MARGIN = 16;  // 编辑框与面板之间的最小间距
    mindMap.opt.reservedPadding = function () {
      const panel = document.getElementById("ai-panel");
      if (!panel || panel.classList.contains("hidden")) return null;
      const pr = panel.getBoundingClientRect();
      const vw = window.innerWidth;
      const vh = window.innerHeight;
      // 面板在右侧：右边预留 = vw - panel.left + margin
      // 面板在左侧：左边预留 = panel.right + margin
      // 面板在下方：底部预留 = vh - panel.top + margin
      // 只对实际遮挡方向设值，避免误判
      return {
        right: (pr.right > vw / 2) ? Math.max(0, vw - pr.left + MARGIN) : 0,
        left: (pr.left < vw / 2 && pr.right < vw / 2) ? Math.max(0, pr.right + MARGIN) : 0,
        bottom: (pr.bottom > vh / 2) ? Math.max(0, vh - pr.top + MARGIN) : 0,
        top: 0,
      };
    };
  }

  /* ── 居中定位避让 AI 面板 ──
   * 库的 renderer.moveNodeToCenter 以整块画布中心为目标，面板浮在画布上时
   * 居中后节点可能被面板盖住。这里覆写该方法：先把面板矩形从画布可用区里
   * 抠掉，取剩余区域中最大的一块（上/下/左/右四条带）的中心作为居中目标。
   * 方向键切换节点（KeyboardNavigation → GO_TARGET_NODE）、搜索定位、大纲定位、
   * Esc 回位、回到中心主题全都走这个方法，一处覆盖。
   * 面板未打开/未遮挡画布时行为与原生完全一致。
   */
  const MIN_BAND = 80; // 可用带子小于这个尺寸视为不可用（贴在画布边的残条）
  function unobstructedCenter(mindMap) {
    const el = mindMap && mindMap.el;
    const panel = document.getElementById("ai-panel");
    if (!el || !panel || panel.classList.contains("hidden")) return null;
    const er = el.getBoundingClientRect();
    const pr = panel.getBoundingClientRect();
    if (!er.width || !er.height || !pr.width || !pr.height) return null;
    // 面板矩形换算到画布局部坐标
    const l = pr.left - er.left, t = pr.top - er.top;
    const r = pr.right - er.left, b = pr.bottom - er.top;
    // 完全没盖住画布
    if (r <= 0 || l >= er.width || b <= 0 || t >= er.height) return null;
    const cx = Math.min(Math.max(l, 0), er.width);   // 面板左边裁到画布内
    const cr = Math.min(Math.max(r, 0), er.width);   // 面板右边
    const ct = Math.min(Math.max(t, 0), er.height);
    const cb = Math.min(Math.max(b, 0), er.height);
    const bands = [
      { x: 0, y: 0, w: cx, h: er.height },                    // 面板左侧
      { x: cr, y: 0, w: er.width - cr, h: er.height },        // 面板右侧
      { x: 0, y: 0, w: er.width, h: ct },                     // 面板上方
      { x: 0, y: cb, w: er.width, h: er.height - cb },        // 面板下方
    ];
    let best = null;
    for (let i = 0; i < bands.length; i++) {
      const bd = bands[i];
      if (bd.w < MIN_BAND || bd.h < MIN_BAND) continue;
      if (!best || bd.w * bd.h > best.w * best.h) best = bd;
    }
    if (!best) return null;
    return { x: best.x + best.w / 2, y: best.y + best.h / 2 };
  }

  function installCenterWithPanel(mindMap) {
    const renderer = mindMap && mindMap.renderer;
    if (!renderer || typeof renderer.moveNodeToCenter !== "function") return;
    if (renderer.__comindCenterPatched) return;
    renderer.__comindCenterPatched = true;
    const orig = renderer.moveNodeToCenter;
    renderer.moveNodeToCenter = function (node, resetScale) {
      let center = null;
      try { center = unobstructedCenter(mindMap); } catch (_) { center = null; }
      if (!center || !node) return orig.call(this, node, resetScale);
      let resetScaleOnMoveNodeToCenter = mindMap.opt.resetScaleOnMoveNodeToCenter;
      if (resetScale !== undefined) resetScaleOnMoveNodeToCenter = resetScale;
      const { transform, state } = mindMap.view.getTransformData();
      let { left, top, width, height } = node;
      if (!resetScaleOnMoveNodeToCenter) {
        left *= transform.scaleX; top *= transform.scaleY;
        width *= transform.scaleX; height *= transform.scaleY;
      }
      const offsetX = center.x - state.x - (left + width / 2);
      const offsetY = center.y - state.y - (top + height / 2);
      mindMap.view.translateX(offsetX);
      mindMap.view.translateY(offsetY);
      if (resetScaleOnMoveNodeToCenter) mindMap.view.setScale(1);
    };
  }

  /* ── 语言切换：收到 lang_change 事件后重建面板 DOM ── */
  function rebuildForLang() {
    _lang = null; // 清缓存，下次 lang() 重新从 localStorage 读
    const wasOpen = !document.getElementById("ai-panel")?.classList.contains("hidden");
    // 断开 SSE/轮询/浮标并销毁旧 DOM
    _viewEpoch++;
    disconnectSSE();
    stopPolling();
    hideSelBtn();
    hideThinking();
    _currentBubble = null;
    _streamRaw = "";
    _streaming = false;
    _sending = false;
    const oldPanel = document.getElementById("ai-panel");
    const oldFab = document.getElementById("ai-fab");
    const oldToast = document.getElementById("ai-toast");
    if (oldPanel) oldPanel.remove();
    if (oldFab) oldFab.remove();
    if (oldToast) oldToast.remove();
    // 重建
    createDOM();
    if (wasOpen) togglePanel();
  }

  /* ── 节点右键：复制路径 / 引用 / 助理短码 ──
   * 目的：把“脑图里哪个位置”变成一句可直接粘贴的话。
   * 三种粒度：人类可读路径 → 带 uid（agent 可直接 get_subtree）→ 带 @handle（连助理一起指到）。
   */
  function nodeFromDom(target) {
    const renderer = _mindMap && _mindMap.renderer;
    const root = renderer && renderer.root;
    if (!root || !target) return null;
    // 节点 group 带 .smm-node class；先从事件目标向上拿到那个 g，再反查是哪个节点
    let hitEl = target;
    if (target.closest) hitEl = target.closest(".smm-node") || target;
    let found = null;
    let foundDepth = -1;
    const walk = (n, depth) => {
      if (!n) return;
      const el = n.group && n.group.node;
      if (el && (el === hitEl || el === target || (el.contains && el.contains(target)))) {
        // 取“最深”命中的节点：避免父级 group 包住子节点时误判
        if (depth > foundDepth) { found = n; foundDepth = depth; }
      }
      const kids = n.children || [];
      for (let i = 0; i < kids.length; i++) walk(kids[i], depth + 1);
    };
    walk(root, 0);
    return found;
  }
  function dataPathToUid(root, uid, acc) {
    if (!root || !uid) return null;
    const d = root.data || (root.nodeData && root.nodeData.data) || {};
    const raw = stripHtml(d.text || "") || "(空)";
    // 长文本节点（备注型/整段想法）会把路径撑爆——只截前 20 字，
    // 精确定位靠后面的 #uid，路径只用来看“在哪”
    const here = acc.concat([raw.length > 20 ? raw.slice(0, 20) + "…" : raw]);
    if (d.uid === uid) return here;
    const kids = root.children || [];
    for (let i = 0; i < kids.length; i++) {
      const r = dataPathToUid(kids[i], uid, here);
      if (r) return r;
    }
    return null;
  }
  function nodeRefs(node) {
    const d = (node && node.nodeData && node.nodeData.data) || {};
    const uid = d.uid || "";
    const tree = _mindMap.renderer.renderTree;
    const path = dataPathToUid(tree, uid, []) || [stripHtml(d.text || "")];
    const pathText = path.join(" > ");
    const ag = _agents.find((a) => (a.branch_uid || "") === uid);
    const handle = ag && ag.handle ? "@" + ag.handle : "";
    return {
      uid: uid,
      pathText: pathText,
      withUid: uid ? pathText + " #" + uid : pathText,
      withAgent: handle ? (uid ? pathText + " #" + uid + " " + handle : pathText + " " + handle) : "",
      handle: handle,
    };
  }
  let _nodeMenuEl = null;
  let _nodeMenuBindTimer = 0;
  function closeNodeMenu() {
    if (_nodeMenuBindTimer) { clearTimeout(_nodeMenuBindTimer); _nodeMenuBindTimer = 0; }
    if (_nodeMenuEl) { _nodeMenuEl.remove(); _nodeMenuEl = null; }
    document.removeEventListener("click", closeNodeMenu, true);
    document.removeEventListener("keydown", onNodeMenuKey, true);
  }
  function onNodeMenuKey(e) { if (e.key === "Escape") closeNodeMenu(); }
  function fallbackCopyText(text) {
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.left = "-9999px";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand("copy");
      ta.remove();
      return !!ok;
    } catch (_) {
      return false;
    }
  }
  function copyText(text, okMsg) {
    if (!text) return;
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(() => toast(okMsg || text)).catch(() => {
        toast(fallbackCopyText(text) ? (okMsg || text) : text);
      });
    } else {
      toast(fallbackCopyText(text) ? (okMsg || text) : text);
    }
  }
  function showNodeMenu(x, y, refs) {
    closeNodeMenu();
    const el = document.createElement("div");
    el.className = "ai-node-menu";
    const items = [
      { label: t("menuCopyPath"), text: refs.pathText },
      { label: t("menuCopyRef"), text: refs.withUid },
    ];
    if (refs.withAgent) items.push({ label: t("menuCopyAgentRef"), text: refs.withAgent });
    items.forEach((it) => {
      const row = document.createElement("div");
      row.className = "ai-node-menu-item";
      row.textContent = it.label;
      row.title = it.text;
      row.addEventListener("click", () => {
        closeNodeMenu();
        copyText(it.text, t("menuCopied", { text: it.text }));
      });
      el.appendChild(row);
    });
    document.body.appendChild(el);
    const r = el.getBoundingClientRect();
    el.style.left = Math.max(8, Math.min(x, window.innerWidth - r.width - 8)) + "px";
    el.style.top = Math.max(8, Math.min(y, window.innerHeight - r.height - 8)) + "px";
    _nodeMenuEl = el;
    _nodeMenuBindTimer = setTimeout(() => {
      _nodeMenuBindTimer = 0;
      if (_nodeMenuEl !== el) return;
      document.addEventListener("click", closeNodeMenu, true);
      document.addEventListener("keydown", onNodeMenuKey, true);
    }, 0);
  }
  function installNodeContextMenu(mindMap) {
    // 关键：**不阻止默认**——CoMind 自己的右键菜单（Vue Contextmenu.vue）靠
    // simple-mind-map 的 node_contextmenu 事件弹出，一旦 preventDefault/stopPropagation
    // 就会把它顶掉。这里改成「不接管、只在它弹出来后追加我们的三项」。
    let lastRightNode = null;
    let lastAt = 0;
    const activeOf = () => (mindMap.renderer && mindMap.renderer.activeNodeList) || [];
    mindMap.on("node_mousedown", (node, e) => {
      if (e && (e.which === 3 || e.button === 2)) lastRightNode = node;
    });

    function menuItems(refs) {
      const items = [
        { label: t("menuCopyPath"), text: refs.pathText },
        { label: t("menuCopyRef"), text: refs.withUid },
      ];
      if (refs.withAgent) items.push({ label: t("menuCopyAgentRef"), text: refs.withAgent });
      return items;
    }

    function closeNativeMenu() {
      // 原菜单靠这些总线事件 hide；发一个 draw_click 就能关掉
      if (window.$bus && window.$bus.$emit) window.$bus.$emit("draw_click", {});
      closeNodeMenu();
    }

    function clearInjectedMenuItems() {
      const menu = document.querySelector(".contextmenuContainer");
      if (!menu) return;
      menu.querySelectorAll(".comind-copy-item").forEach((n) => n.remove());
    }

    // 把三项插到 CoMind 原生右键菜单**最前面**（带分隔线），样式沿用它的 .item
    function injectIntoNativeMenu(refs) {
      // 注意：.contextmenuContainer 是 position:fixed —— offsetParent 恒为 null，
      // 不能拿它判断可见性（踩过）。v-if 控制渲染，查到就算存在。
      const menu = document.querySelector(".contextmenuContainer");
      if (!menu) return false;
      // 每次右键都先清掉旧节点注入项，避免连续右键不同节点时复用到上一节点的复制文本
      menu.querySelectorAll(".comind-copy-item").forEach((n) => n.remove());
      const anchor = menu.querySelector(".item") || null;
      // Contextmenu.vue 用的是 <style scoped>：构建后所有规则都带 [data-v-xxxx] 属性选择器
      // （如 .contextmenuContainer .item[data-v-06d71531]）。动态插入的元素没有这个属性 →
      // 完全匹配不到样式（无 height/padding/flex）→ 天然对不齐。
      // 这里把 menu 上的 data-v-* 属性复制到新元素上，直接继承原生样式（含 hover）。
      const scopeAttrs = Array.from(menu.attributes).filter((a) => a.name.indexOf("data-v-") === 0);
      const adopt = (el) => {
        scopeAttrs.forEach((a) => el.setAttribute(a.name, a.value));
        return el;
      };
      const nodes = [];
      menuItems(refs).forEach((it) => {
        const row = adopt(document.createElement("div"));
        row.className = "item comind-copy-item";
        const name = adopt(document.createElement("span"));
        name.className = "name";
        name.textContent = it.label;
        // .item 是 flex + space-between（name 左 / desc 右）：
        // 必须有空的 .desc 占位，否则文字会顶到右边、与下面的项对不齐
        const desc = adopt(document.createElement("span"));
        desc.className = "desc";
        desc.textContent = "";
        row.appendChild(name);
        row.appendChild(desc);
        row.title = it.text;
        row.addEventListener("click", (ev) => {
          ev.stopPropagation();
          copyText(it.text, t("menuCopied", { text: it.text }));
          closeNativeMenu();
        });
        nodes.push(row);
      });
      const line = adopt(document.createElement("div"));
      line.className = "splitLine comind-copy-item";
      // 插到最前：我们的三项 + 分隔线，再接原生项
      const frag = document.createDocumentFragment();
      nodes.forEach((n) => frag.appendChild(n));
      frag.appendChild(line);
      if (anchor && anchor.parentNode === menu) menu.insertBefore(frag, anchor);
      else menu.appendChild(frag);
      // 追加约 87px 后可能超出视口底部，重新夹紧 top
      const mr = menu.getBoundingClientRect();
      if (mr.bottom > window.innerHeight - 8) {
        menu.style.top = Math.max(8, window.innerHeight - mr.height - 8) + "px";
      }
      return true;
    }

    function resolveNode(e) {
      return nodeFromDom(e.target) || lastRightNode || activeOf()[0] || null;
    }

    document.addEventListener("contextmenu", (e) => {
      const el = e.target && e.target.closest ? e.target.closest(".smm-node") : null;
      if (!el) {
        // 空白画布右键：清理上次节点菜单残留的复制项
        clearInjectedMenuItems();
        setTimeout(clearInjectedMenuItems, 60);
        return;
      }
      const node = resolveNode(e);
      if (!node) {
        console.warn("[comind] 右键在节点上但未能定位节点实例");
        return;
      }
      const refs = nodeRefs(node);
      if (!refs.uid) return;
      if (!prefGet("nodecopy")) return;   // 偏好在设置里关掉了就不碰原生菜单
      // 等 Vue 把原菜单渲染出来再追加（同一帧太早）
      setTimeout(() => {
        if (injectIntoNativeMenu(refs)) return;
        // 兜底：原菜单没出现（其他宿主/版本）才用自带菜单
        const now = Date.now();
        if (now - lastAt < 60) return;
        lastAt = now;
        showNodeMenu(e.clientX, e.clientY, refs);
      }, 60);
    }, true);
  }

  function init(mindMap) {
    if (document.getElementById("ai-fab")) return;
    _mindMap = mindMap;
    installShortcutGuard(mindMap);
    installReservedPadding(mindMap);
    installCenterWithPanel(mindMap);
    installEscBackToCanvas(mindMap);
    installNodeContextMenu(mindMap);
    // 交互偏好：启动时套用（用量条显隐 / 标签短码）
    setTimeout(applyPrefs, 0);
    setTimeout(applyPrefs, 800);
    // 深色状态与文件里的 localConfig.isDark 对齐（store 就绪后再同步）
    setTimeout(syncDarkState, 0);
    setTimeout(syncDarkState, 800);
    createDOM();
    // 预拉一次 agents，确保未打开面板前右键节点也能拿到 @handle
    refreshAgents();
    // 暴露给顶栏 AI 按钮（ToolbarNodeBtnList.vue aiAssist）
    window.__aiAssist = nodeAssist;
    // 语言切换时重建面板
    if (window.$bus) window.$bus.$on("lang_change", rebuildForLang);
    window.addEventListener("pagehide", () => {
      disconnectSSE();
      stopPolling();
    });
    // 恢复面板开关状态（服务端持久化；流式状态由后端事件重放恢复）
    fetch(api("panel")).then((r) => r.json()).then((d) => {
      if (d.open) togglePanel();
    }).catch(() => {});
    // Ctrl+Alt+N：新建会话（选中节点 → 该节点分支；未选中 → root）
    // 不用 Ctrl+N：Chrome 保留快捷键（新建窗口）页面 JS 无法拦截，必须用非保留组合
    // 不走 togglePanel（其"恢复上次 session"逻辑会异步覆盖新建意图），直接打开面板 + newAgent
    document.addEventListener("keydown", (e) => {
      // key 匹配加 keyCode/code 兜底：中文输入法（IME）激活时 e.key 可能是
      // "Process"/"Unidentified"（keyCode 229），只用 e.key 会静默失效
      const isN = e.key === "n" || e.key === "N" || e.keyCode === 78 || e.code === "KeyN";
      if ((e.ctrlKey || e.metaKey) && e.altKey && isN) {
        e.preventDefault();
        const panel = document.getElementById("ai-panel");
        if (panel.classList.contains("hidden")) {
          panel.classList.remove("hidden");
          document.getElementById("ai-fab").classList.add("active");
          fetch(api("panel"), {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ open: true }),
          }).catch(() => {});
          loadModels();
          startPolling();
        }
        newAgent();
      }
      // Ctrl+Alt+PageUp / PageDown：按更新时间切换上一个/下一个会话
      if ((e.ctrlKey || e.metaKey) && e.altKey && (e.key === "PageUp" || e.code === "PageUp")) {
        e.preventDefault();
        stepSession(-1);
        return;
      }
      if ((e.ctrlKey || e.metaKey) && e.altKey && (e.key === "PageDown" || e.code === "PageDown")) {
        e.preventDefault();
        stepSession(1);
        return;
      }
      // Ctrl+J：当前节点求助（不抢 Ctrl+Shift+J Chrome DevTools）
      const isJ = e.key === "j" || e.key === "J" || e.code === "KeyJ";
      if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && isJ) {
        const tag = (e.target.tagName || "").toLowerCase();
        if (tag === "input" || tag === "textarea") return;
        e.preventDefault();
        nodeAssist();
      }
    });
  }

  if (window.$bus) {
    window.$bus.$on("app_inited", init);
  } else {
    window.addEventListener("load", () => {
      const t = setInterval(() => {
        if (window.$bus) {
          clearInterval(t);
          window.$bus.$on("app_inited", init);
        }
      }, 300);
    });
  }
})();
