/* ============================================================
 * LangGraph Chat — 前端主逻辑
 * ============================================================ */
(function () {
  'use strict';

  var MD = window.WHPMarkdown;
  var $ = function (id) { return document.getElementById(id); };

  /* ------------------------------------------------------------
   * 图标
   * ------------------------------------------------------------ */
  var ICONS = {
    copy: '<svg viewBox="0 0 24 24"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V6a2 2 0 0 1 2-2h9"/></svg>',
    refresh: '<svg viewBox="0 0 24 24"><path d="M20 11a8 8 0 0 0-14.9-3M4 4v4h4M4 13a8 8 0 0 0 14.9 3M20 20v-4h-4"/></svg>',
    edit: '<svg viewBox="0 0 24 24"><path d="M4 20h4l10.5-10.5a2.1 2.1 0 0 0-3-3L5 17v3Z"/><path d="m13.5 6.5 3 3"/></svg>',
    trash: '<svg viewBox="0 0 24 24"><path d="M4 7h16M9 7V5a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12"/><path d="M10 11v6M14 11v6"/></svg>',
    send: '<svg class="ico-send" viewBox="0 0 24 24"><path d="M12 19V5M5.5 11.5 12 5l6.5 6.5"/></svg>',
    stop: '<svg viewBox="0 0 24 24"><rect x="6.5" y="6.5" width="11" height="11" rx="2.2" fill="currentColor" stroke="none"/></svg>',
    file: '<svg viewBox="0 0 24 24"><path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8l-5-5Z"/><path d="M14 3v5h5"/></svg>',
    close: '<svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6 6 18"/></svg>',
    warning: '<svg viewBox="0 0 24 24"><path d="M12 3 2.5 20h19L12 3Z"/><path d="M12 10v4M12 17.2v.2"/></svg>',
    bulb: '<svg viewBox="0 0 24 24"><path d="M9 18h6M10 21h4M12 3a6 6 0 0 0-3.6 10.8c.7.5 1.1 1.3 1.1 2.2h5c0-.9.4-1.7 1.1-2.2A6 6 0 0 0 12 3Z"/></svg>',
    globe: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14.5 14.5 0 0 1 0 18M12 3a14.5 14.5 0 0 0 0 18"/></svg>',
    chevDown: '<svg class="chev" viewBox="0 0 24 24"><path d="m6 9 6 6 6-6"/></svg>',
    check: '<svg class="opt-check" viewBox="0 0 24 24"><path d="m5 12 5 5 9-10"/></svg>',
    paperclip: '<svg viewBox="0 0 24 24"><path d="M21 11.5 12.7 19.8a5 5 0 0 1-7.1-7.1l8.5-8.5a3.4 3.4 0 0 1 4.8 4.8l-8.4 8.4a1.8 1.8 0 0 1-2.6-2.6l7.6-7.6"/></svg>'
  };

  var ASSISTANT_LOGO =
    '<svg viewBox="0 0 32 32"><rect width="32" height="32" rx="9" fill="#4d6bfe"/>' +
    '<path d="M8.5 11.2C8.5 9.7 9.7 8.5 11.2 8.5h9.6c1.5 0 2.7 1.2 2.7 2.7v6.2c0 1.5-1.2 2.7-2.7 2.7H15l-4.2 3.4v-3.4h.4c-1.5 0-2.7-1.2-2.7-2.7v-6.2Z" fill="#fff"/>' +
    '<circle cx="13.2" cy="14.3" r="1.25" fill="#4d6bfe"/><circle cx="18.8" cy="14.3" r="1.25" fill="#4d6bfe"/>' +
    '<path d="M13.4 17.2c1.5 1 3.7 1 5.2 0" stroke="#4d6bfe" stroke-width="1.25" fill="none" stroke-linecap="round"/></svg>';

  /* ------------------------------------------------------------
   * 状态
   * ------------------------------------------------------------ */
  var LS = {
    get: function (k, d) {
      try { var v = localStorage.getItem(k); return v === null ? d : v; } catch (e) { return d; }
    },
    set: function (k, v) {
      try { localStorage.setItem(k, v); } catch (e) { /* ignore */ }
    }
  };

  var state = {
    conversations: [],
    currentId: null,
    messages: [],
    models: [],
    defaultModel: '',
    model: LS.get('whp.model', ''),
    deepThink: LS.get('whp.deepThink', '0') === '1',
    search: LS.get('whp.search', '0') === '1',
    theme: LS.get('whp.theme', 'light'),
    attachments: [],
    streaming: false,
    abortController: null,
    openSeq: 0
  };

  /* ------------------------------------------------------------
   * 通用工具
   * ------------------------------------------------------------ */
  function toast(msg, ms) {
    var el = $('toast');
    el.textContent = msg;
    el.classList.add('show');
    clearTimeout(toast._t);
    toast._t = setTimeout(function () { el.classList.remove('show'); }, ms || 2200);
  }

  async function api(path, options) {
    var opts = Object.assign({}, options || {});
    if (opts.body && typeof opts.body !== 'string' && !(opts.body instanceof FormData)) {
      opts.body = JSON.stringify(opts.body);
      opts.headers = Object.assign({ 'Content-Type': 'application/json' }, opts.headers || {});
    }
    var resp = await fetch(path, opts);
    if (!resp.ok) {
      var msg = '请求失败（' + resp.status + '）';
      try {
        var data = await resp.json();
        if (data && data.detail) msg = typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail);
      } catch (e) { /* ignore */ }
      var err = new Error(msg);
      err.status = resp.status;
      throw err;
    }
    if (resp.status === 204) return null;
    return resp.json();
  }

  async function copyText(text) {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
      } else {
        var ta = document.createElement('textarea');
        ta.value = text;
        ta.style.position = 'fixed';
        ta.style.opacity = '0';
        document.body.appendChild(ta);
        ta.select();
        document.execCommand('copy');
        ta.remove();
      }
      toast('已复制到剪贴板');
    } catch (e) {
      toast('复制失败，请手动选择复制');
    }
  }

  function formatSize(bytes) {
    var n = Number(bytes) || 0;
    if (n < 1024) return n + ' B';
    if (n < 1024 * 1024) return (n / 1024).toFixed(n < 10240 ? 1 : 0) + ' KB';
    return (n / 1024 / 1024).toFixed(1) + ' MB';
  }

  function hostOf(url) {
    try { return new URL(url).hostname.replace(/^www\./, ''); } catch (e) { return ''; }
  }

  function autoGrow(ta) {
    ta.style.height = 'auto';
    ta.style.height = Math.min(ta.scrollHeight, ta === $('input') ? 200 : 260) + 'px';
  }

  /* ------------------------------------------------------------
   * 主题
   * ------------------------------------------------------------ */
  function applyTheme() {
    document.documentElement.setAttribute('data-theme', state.theme);
    $('themeLabel').textContent = state.theme === 'dark' ? '浅色模式' : '深色模式';
  }

  function toggleTheme() {
    state.theme = state.theme === 'dark' ? 'light' : 'dark';
    LS.set('whp.theme', state.theme);
    applyTheme();
  }

  /* ------------------------------------------------------------
   * 模型
   * ------------------------------------------------------------ */
  async function loadModels() {
    try {
      var data = await api('/api/models');
      state.models = data.models || [];
      state.defaultModel = data.default || '';
      if (!state.model || state.models.indexOf(state.model) === -1) {
        state.model = state.defaultModel || state.models[0] || '';
      }
      updateModelLabels();
      renderModelMenu();
    } catch (e) {
      toast('加载模型列表失败：' + e.message);
      $('modelName').textContent = '未连接';
    }
  }

  function updateModelLabels() {
    $('modelName').textContent = state.model || '未配置模型';
    $('composerModel').textContent = state.model || '';
  }

  function renderModelMenu() {
    var menu = $('modelMenu');
    menu.innerHTML = '';
    var label = document.createElement('div');
    label.className = 'model-menu-label';
    label.textContent = '选择模型';
    menu.appendChild(label);
    state.models.forEach(function (id) {
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'model-option' + (id === state.model ? ' selected' : '');
      b.setAttribute('role', 'option');
      var span = document.createElement('span');
      span.className = 'opt-id';
      span.textContent = id;
      b.appendChild(span);
      if (id === state.model) b.insertAdjacentHTML('beforeend', ICONS.check);
      b.addEventListener('click', function () { selectModel(id); });
      menu.appendChild(b);
    });
  }

  function toggleModelMenu(open) {
    var menu = $('modelMenu');
    var show = open === undefined ? !menu.classList.contains('open') : open;
    menu.classList.toggle('open', show);
    $('modelBtn').setAttribute('aria-expanded', String(show));
  }

  function selectModel(id) {
    state.model = id;
    LS.set('whp.model', id);
    updateModelLabels();
    renderModelMenu();
    toggleModelMenu(false);
    if (state.currentId) {
      api('/api/conversations/' + state.currentId, { method: 'PATCH', body: { model: id } })
        .then(function (conv) { if (conv && conv.id) upsertConversation(conv, false); })
        .catch(function () { /* ignore */ });
    }
  }

  /* ------------------------------------------------------------
   * 会话列表
   * ------------------------------------------------------------ */
  async function loadConversations() {
    try {
      var data = await api('/api/conversations');
      state.conversations = data.conversations || [];
      renderConvList();
    } catch (e) {
      toast('加载历史对话失败：' + e.message);
    }
  }

  function upsertConversation(conv, rerender) {
    if (!conv || !conv.id) return;
    var idx = -1;
    for (var i = 0; i < state.conversations.length; i++) {
      if (state.conversations[i].id === conv.id) { idx = i; break; }
    }
    if (idx >= 0) state.conversations[idx] = Object.assign({}, state.conversations[idx], conv);
    else state.conversations.unshift(conv);
    state.conversations.sort(function (a, b) { return (b.updated_at || 0) - (a.updated_at || 0); });
    if (rerender) renderConvList();
    if (state.currentId === conv.id) {
      $('chatTitle').textContent = conv.title || '';
      $('chatTitle').title = conv.title || '';
      document.title = (conv.title ? conv.title + ' - ' : '') + 'LangGraph Chat';
    }
  }

  function renderConvList() {
    var list = $('convList');
    list.innerHTML = '';
    if (!state.conversations.length) {
      var empty = document.createElement('div');
      empty.className = 'sidebar-empty';
      empty.textContent = '还没有历史对话，点击上方开启新对话';
      list.appendChild(empty);
      return;
    }
    var groups = [['今天', []], ['昨天', []], ['7 天内', []], ['30 天内', []], ['更早', []]];
    var now = new Date();
    var startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime() / 1000;
    var day = 86400;
    state.conversations.forEach(function (c) {
      var t = c.updated_at || c.created_at || 0;
      var gi = 4;
      if (t >= startOfToday) gi = 0;
      else if (t >= startOfToday - day) gi = 1;
      else if (t >= startOfToday - 7 * day) gi = 2;
      else if (t >= startOfToday - 30 * day) gi = 3;
      groups[gi][1].push(c);
    });
    groups.forEach(function (g) {
      if (!g[1].length) return;
      var gl = document.createElement('div');
      gl.className = 'conv-group-label';
      gl.textContent = g[0];
      list.appendChild(gl);
      g[1].forEach(function (c) { list.appendChild(convItemEl(c)); });
    });
  }

  function convItemEl(c) {
    var el = document.createElement('div');
    el.className = 'conv-item' + (c.id === state.currentId ? ' active' : '');
    el.dataset.id = c.id;
    el.title = c.title || '新对话';

    var title = document.createElement('span');
    title.className = 'conv-title';
    title.textContent = c.title || '新对话';
    el.appendChild(title);

    var actions = document.createElement('div');
    actions.className = 'conv-actions';

    var renameBtn = document.createElement('button');
    renameBtn.type = 'button';
    renameBtn.className = 'conv-act';
    renameBtn.title = '重命名';
    renameBtn.innerHTML = ICONS.edit;
    renameBtn.addEventListener('click', function (e) { e.stopPropagation(); startRenameConv(el, c); });

    var delBtn = document.createElement('button');
    delBtn.type = 'button';
    delBtn.className = 'conv-act danger';
    delBtn.title = '删除';
    delBtn.innerHTML = ICONS.trash;
    delBtn.addEventListener('click', function (e) { e.stopPropagation(); deleteConversation(c); });

    actions.appendChild(renameBtn);
    actions.appendChild(delBtn);
    el.appendChild(actions);

    el.addEventListener('click', function () { openConversation(c.id); });
    return el;
  }

  function startRenameConv(el, c) {
    if (el.classList.contains('editing')) return;
    el.classList.add('editing');
    var titleEl = el.querySelector('.conv-title');
    var input = document.createElement('input');
    input.className = 'conv-title-input';
    input.value = c.title || '';
    titleEl.replaceWith(input);
    input.focus();
    input.select();
    var finished = false;

    function finish(save) {
      if (finished) return;
      finished = true;
      var val = input.value.trim();
      if (save && val && val !== c.title) {
        api('/api/conversations/' + c.id, { method: 'PATCH', body: { title: val } })
          .then(function (updated) { upsertConversation(updated, true); })
          .catch(function (e) { toast('重命名失败：' + e.message); renderConvList(); });
      } else {
        renderConvList();
      }
    }

    input.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') { e.preventDefault(); finish(true); }
      else if (e.key === 'Escape') { e.preventDefault(); finish(false); }
    });
    input.addEventListener('blur', function () { finish(true); });
    input.addEventListener('click', function (e) { e.stopPropagation(); });
  }

  async function deleteConversation(c) {
    if (!window.confirm('确定删除对话「' + (c.title || '新对话') + '」吗？此操作不可恢复。')) return;
    try {
      await api('/api/conversations/' + c.id, { method: 'DELETE' });
      state.conversations = state.conversations.filter(function (x) { return x.id !== c.id; });
      if (state.currentId === c.id) newChat();
      else renderConvList();
      toast('对话已删除');
    } catch (e) {
      toast('删除失败：' + e.message);
    }
  }

  /* ------------------------------------------------------------
   * 视图切换 / 路由
   * ------------------------------------------------------------ */
  function showView() {
    var inChat = state.currentId !== null;
    $('welcome').classList.toggle('hidden', inChat);
    $('chat').classList.toggle('hidden', !inChat);
    $('exportBtn').classList.toggle('hidden', !inChat);
    if (!inChat) {
      $('chatTitle').textContent = '';
      $('chatTitle').title = '';
      document.title = 'LangGraph Chat - 智能助手';
    } else {
      var c = null;
      for (var i = 0; i < state.conversations.length; i++) {
        if (state.conversations[i].id === state.currentId) { c = state.conversations[i]; break; }
      }
      if (c) upsertConversation(c, false);
    }
    updateScrollBottomBtn();
  }

  function newChat() {
    if (state.streaming) { stopStreaming(); setStreaming(false); }
    state.currentId = null;
    state.messages = [];
    $('messages').innerHTML = '';
    if (location.hash) history.replaceState(null, '', location.pathname + location.search);
    showView();
    renderConvList();
    setSidebarOpen(false);
    $('input').focus();
  }

  async function openConversation(id) {
    if (state.currentId === id && state.messages.length) { setSidebarOpen(false); return; }
    if (state.streaming) { stopStreaming(); setStreaming(false); }
    var seq = ++state.openSeq;
    try {
      var data = await api('/api/conversations/' + id);
      if (seq !== state.openSeq) return;
      state.currentId = id;
      state.messages = data.messages || [];
      upsertConversation(data.conversation, false);
      if (data.conversation && data.conversation.model && state.models.indexOf(data.conversation.model) !== -1) {
        state.model = data.conversation.model;
        LS.set('whp.model', state.model);
        updateModelLabels();
        renderModelMenu();
      }
      renderAllMessages();
      showView();
      renderConvList();
      setSidebarOpen(false);
      history.replaceState(null, '', '#/chat/' + id);
      scrollToBottom(true);
      updateScrollBottomBtn();
    } catch (e) {
      if (seq !== state.openSeq) return;
      toast('打开对话失败：' + e.message);
      if (e.status === 404) { loadConversations(); state.currentId = null; showView(); }
    }
  }

  function routeFromHash() {
    var m = location.hash.match(/^#\/chat\/([a-f0-9]+)$/i);
    if (m) {
      var exists = state.conversations.some(function (c) { return c.id === m[1]; });
      if (exists) { openConversation(m[1]); return; }
      history.replaceState(null, '', location.pathname + location.search);
    }
    showView();
  }

  /* ------------------------------------------------------------
   * 侧边栏
   * ------------------------------------------------------------ */
  function isMobile() { return window.matchMedia('(max-width: 860px)').matches; }

  function toggleSidebar() {
    if (isMobile()) {
      document.body.classList.toggle('sidebar-open');
    } else {
      document.body.classList.toggle('sidebar-collapsed');
      LS.set('whp.sidebarCollapsed', document.body.classList.contains('sidebar-collapsed') ? '1' : '0');
    }
  }

  function setSidebarOpen(open) {
    document.body.classList.toggle('sidebar-open', !!open);
  }

  /* ------------------------------------------------------------
   * 附件
   * ------------------------------------------------------------ */
  function fileChip(att, opts) {
    opts = opts || {};
    var chip = document.createElement('span');
    chip.className = 'file-chip' + (opts.className ? ' ' + opts.className : '');
    chip.innerHTML = ICONS.file;
    var name = document.createElement('span');
    name.className = 'file-name';
    name.textContent = att.name || '文件';
    name.title = att.name || '';
    chip.appendChild(name);
    if (att.size) {
      var s = document.createElement('span');
      s.className = 'file-size';
      s.textContent = formatSize(att.size);
      chip.appendChild(s);
    }
    if (opts.onRemove) {
      var x = document.createElement('button');
      x.type = 'button';
      x.className = 'chip-x can-remove';
      x.title = '移除';
      x.innerHTML = ICONS.close;
      x.addEventListener('click', function (e) { e.stopPropagation(); opts.onRemove(); });
      chip.appendChild(x);
    }
    return chip;
  }

  function renderAttachPreview() {
    var box = $('attachPreview');
    box.innerHTML = '';
    state.attachments.forEach(function (att, i) {
      var chip = fileChip(att, {
        className: att.uploading ? 'uploading' : '',
        onRemove: att.uploading ? null : function () {
          state.attachments.splice(i, 1);
          renderAttachPreview();
        }
      });
      box.appendChild(chip);
    });
    updateSendBtn();
  }

  async function uploadFile(file) {
    if (file.size > 30 * 1024 * 1024) throw new Error('超过 30MB 限制');
    var fd = new FormData();
    fd.append('file', file);
    var resp = await fetch('/api/upload', { method: 'POST', body: fd });
    var data = null;
    try { data = await resp.json(); } catch (e) { /* ignore */ }
    if (!resp.ok) throw new Error((data && data.detail) || ('上传失败（' + resp.status + '）'));
    return data;
  }

  async function handleFilesPicked(files) {
    var slots = [];
    for (var i = 0; i < files.length; i++) {
      var file = files[i];
      if (state.attachments.length >= 8) { toast('单条消息最多添加 8 个文件'); break; }
      var placeholder = { id: 'up-' + Math.random().toString(36).slice(2), name: file.name, size: file.size, uploading: true };
      state.attachments.push(placeholder);
      renderAttachPreview();
      slots.push({ file: file, placeholder: placeholder });
    }
    await Promise.all(slots.map(async function (slot) {
      try {
        var meta = await uploadFile(slot.file);
        var idx = state.attachments.indexOf(slot.placeholder);
        if (idx >= 0) state.attachments[idx] = meta;
      } catch (e) {
        var idx2 = state.attachments.indexOf(slot.placeholder);
        if (idx2 >= 0) state.attachments.splice(idx2, 1);
        toast('「' + slot.file.name + '」上传失败：' + e.message);
      }
      renderAttachPreview();
    }));
    $('input').focus();
  }

  /* ------------------------------------------------------------
   * 消息渲染
   * ------------------------------------------------------------ */
  function assistantAvatar() {
    var av = document.createElement('div');
    av.className = 'avatar assistant-avatar';
    av.innerHTML = ASSISTANT_LOGO;
    return av;
  }

  function buildUserMessage(m) {
    var el = document.createElement('div');
    el.className = 'msg user';
    el.dataset.id = m.id || '';

    if (m.attachments && m.attachments.length) {
      var files = document.createElement('div');
      files.className = 'msg-files';
      m.attachments.forEach(function (a) { files.appendChild(fileChip(a)); });
      el.appendChild(files);
    }
    if (m.content) {
      var bubble = document.createElement('div');
      bubble.className = 'bubble';
      bubble.textContent = m.content;
      el.appendChild(bubble);
    }
    var actions = document.createElement('div');
    actions.className = 'msg-actions';
    actions.innerHTML =
      '<button type="button" class="act-btn" data-act="edit" data-tip="编辑">' + ICONS.edit + '</button>' +
      '<button type="button" class="act-btn" data-act="copy" data-tip="复制">' + ICONS.copy + '</button>';
    el.appendChild(actions);
    return el;
  }

  function createThinkBlock(refs, text, mode) {
    var box = document.createElement('div');
    box.className = 'think' + (mode === 'streaming' ? ' expanded' : '');
    box.innerHTML =
      '<button type="button" class="think-head"><span class="think-ico">' + ICONS.bulb + '</span>' +
      '<span class="think-title"></span>' + ICONS.chevDown + '</button>' +
      '<div class="think-body"></div>';
    var title = box.querySelector('.think-title');
    var body = box.querySelector('.think-body');
    title.textContent = mode === 'streaming' ? '思考中…' : '已深度思考';
    if (mode === 'streaming') title.classList.add('streaming');
    body.textContent = text || '';
    box.querySelector('.think-head').addEventListener('click', function () { box.classList.toggle('expanded'); });
    refs.think = box;
    refs.thinkTitle = title;
    refs.thinkBody = body;
    refs.body.insertBefore(box, refs.body.firstChild);
    return box;
  }

  function createSourcesBlock(sources, collapsed) {
    var box = document.createElement('div');
    box.className = 'sources' + (collapsed ? ' collapsed' : '');
    var head = document.createElement('button');
    head.type = 'button';
    head.className = 'sources-head';
    head.innerHTML = '<span class="src-ico">' + ICONS.globe + '</span>';
    var label = document.createElement('span');
    label.className = 'src-label';
    label.textContent = '已搜索到 ' + sources.length + ' 个网页';
    head.appendChild(label);
    head.insertAdjacentHTML('beforeend', ICONS.chevDown);
    head.addEventListener('click', function () { box.classList.toggle('collapsed'); });
    box.appendChild(head);

    var list = document.createElement('div');
    list.className = 'sources-list';
    sources.forEach(function (s, i) {
      var a = document.createElement('a');
      a.className = 'source-item';
      a.href = s.url;
      a.target = '_blank';
      a.rel = 'noopener noreferrer';
      var num = document.createElement('span');
      num.className = 'source-num';
      num.textContent = String(i + 1);
      var main = document.createElement('div');
      main.className = 'source-main';
      var t = document.createElement('div');
      t.className = 'source-title';
      t.textContent = s.title || s.url;
      var host = document.createElement('div');
      host.className = 'source-host';
      host.textContent = hostOf(s.url);
      main.appendChild(t);
      main.appendChild(host);
      a.appendChild(num);
      a.appendChild(main);
      list.appendChild(a);
    });
    box.appendChild(list);
    return box;
  }

  function decorateCitations(root, sources) {
    var n = sources ? sources.length : 0;
    if (!n || !root) return;
    var walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
      acceptNode: function (node) {
        var p = node.parentNode;
        var tag = p && p.nodeName;
        if (tag === 'CODE' || tag === 'PRE' || tag === 'A' || tag === 'SUP' || tag === 'SCRIPT' || tag === 'STYLE') {
          return NodeFilter.FILTER_REJECT;
        }
        return /\[\d{1,2}\]/.test(node.nodeValue) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT;
      }
    });
    var targets = [];
    while (walker.nextNode()) targets.push(walker.currentNode);
    targets.forEach(function (node) {
      var parts = node.nodeValue.split(/(\[\d{1,2}\])/g);
      var frag = document.createDocumentFragment();
      parts.forEach(function (part) {
        var m = part.match(/^\[(\d{1,2})\]$/);
        var num = m ? Number(m[1]) : 0;
        if (num >= 1 && num <= n) {
          var s = sources[num - 1];
          var a = document.createElement('a');
          a.className = 'cite';
          a.textContent = part;
          a.href = s.url;
          a.target = '_blank';
          a.rel = 'noopener noreferrer';
          a.title = s.title || s.url;
          frag.appendChild(a);
        } else if (part) {
          frag.appendChild(document.createTextNode(part));
        }
      });
      node.parentNode.replaceChild(frag, node);
    });
  }

  function updateMd(refs, m) {
    if (refs.typing) { refs.typing.remove(); refs.typing = null; }
    var md = refs.md;
    md.classList.remove('hidden');
    md.classList.toggle('streaming', !!m.streaming);
    md.innerHTML = MD.render(m.content || '');
    decorateCitations(md, m.sources);
  }

  function setSearchStatus(ctx, text) {
    var body = ctx.refs.body;
    if (!text) {
      if (ctx.refs.loading) { ctx.refs.loading.remove(); ctx.refs.loading = null; }
      return;
    }
    var stick = isNearBottom();
    if (!ctx.refs.loading) {
      var el = document.createElement('div');
      el.className = 'src-loading';
      el.innerHTML = '<span class="spinner"></span><span class="src-loading-text"></span>';
      body.insertBefore(el, ctx.refs.md);
      ctx.refs.loading = el;
    }
    ctx.refs.loading.querySelector('.src-loading-text').textContent = text;
    if (stick) scrollToBottom(true);
  }

  function setErrorBox(refs, text) {
    if (refs.error) { refs.error.remove(); refs.error = null; }
    if (!text) return;
    var box = document.createElement('div');
    box.className = 'msg-error';
    box.innerHTML = ICONS.warning;
    var span = document.createElement('span');
    span.textContent = text;
    box.appendChild(span);
    refs.body.appendChild(box);
    refs.error = box;
    refs.el.classList.add('error');
  }

  function addAssistantActions(refs, m, allowRegenerate) {
    if (refs.actions) { refs.actions.remove(); refs.actions = null; }
    var row = document.createElement('div');
    row.className = 'msg-actions';
    var copyBtn = document.createElement('button');
    copyBtn.type = 'button';
    copyBtn.className = 'act-btn';
    copyBtn.dataset.tip = '复制';
    copyBtn.innerHTML = ICONS.copy;
    copyBtn.addEventListener('click', function () { copyText(m.content || ''); });
    row.appendChild(copyBtn);
    if (allowRegenerate && m.id && m.id !== 'temp-assistant') {
      var regenBtn = document.createElement('button');
      regenBtn.type = 'button';
      regenBtn.className = 'act-btn';
      regenBtn.dataset.tip = '重新生成';
      regenBtn.innerHTML = ICONS.refresh;
      regenBtn.addEventListener('click', function () { regenerateMessage(m); });
      row.appendChild(regenBtn);
    }
    refs.body.appendChild(row);
    refs.actions = row;
  }

  function buildAssistantMessage(m, allowRegenerate) {
    var el = document.createElement('div');
    el.className = 'msg assistant' + (m.streaming ? ' streaming' : '');
    el.dataset.id = m.id || '';
    el.appendChild(assistantAvatar());
    var body = document.createElement('div');
    body.className = 'msg-body';
    el.appendChild(body);

    var refs = {
      el: el, body: body, md: null, think: null, thinkTitle: null, thinkBody: null,
      sources: null, loading: null, typing: null, error: null, actions: null
    };

    if (m.reasoning) createThinkBlock(refs, m.reasoning, m.streaming ? 'streaming' : 'done');
    if (m.sources && m.sources.length) {
      refs.sources = createSourcesBlock(m.sources, !m.streaming);
      body.appendChild(refs.sources);
    }
    if (m.streaming && !m.content) {
      refs.typing = document.createElement('div');
      refs.typing.className = 'typing';
      refs.typing.innerHTML = '<i></i><i></i><i></i>';
      body.appendChild(refs.typing);
    }
    refs.md = document.createElement('div');
    refs.md.className = 'md';
    body.appendChild(refs.md);
    if (m.content) updateMd(refs, m);
    else refs.md.classList.add('hidden');

    if (m.error) setErrorBox(refs, m.error);
    if (!m.streaming) addAssistantActions(refs, m, allowRegenerate);
    return refs;
  }

  function renderAllMessages() {
    var box = $('messages');
    box.innerHTML = '';
    var lastAssistantIdx = -1;
    for (var i = state.messages.length - 1; i >= 0; i--) {
      if (state.messages[i].role === 'assistant') { lastAssistantIdx = i; break; }
    }
    state.messages.forEach(function (m, idx) {
      if (m.role === 'user') {
        box.appendChild(buildUserMessage(m));
      } else {
        var refs = buildAssistantMessage(m, idx === lastAssistantIdx && !state.streaming);
        box.appendChild(refs.el);
      }
    });
  }

  /* ------------------------------------------------------------
   * 滚动
   * ------------------------------------------------------------ */
  function isNearBottom() {
    var chat = $('chat');
    return chat.scrollHeight - chat.scrollTop - chat.clientHeight < 150;
  }

  function scrollToBottom(force) {
    var chat = $('chat');
    if (force || isNearBottom()) chat.scrollTop = chat.scrollHeight;
  }

  function updateScrollBottomBtn() {
    var chat = $('chat');
    if (state.currentId === null) { $('scrollBottomBtn').classList.add('hidden'); return; }
    var far = chat.scrollHeight - chat.scrollTop - chat.clientHeight > 260;
    $('scrollBottomBtn').classList.toggle('hidden', !far);
  }

  /* ------------------------------------------------------------
   * 输入区
   * ------------------------------------------------------------ */
  function setStreaming(on) {
    state.streaming = on;
    var btn = $('sendBtn');
    btn.classList.toggle('stop', on);
    btn.innerHTML = on ? ICONS.stop : ICONS.send;
    btn.title = on ? '停止生成' : '发送';
    btn.setAttribute('aria-label', on ? '停止生成' : '发送');
    if (!on) state.abortController = null;
    updateSendBtn();
  }

  function updateSendBtn() {
    var btn = $('sendBtn');
    if (state.streaming) { btn.disabled = false; return; }
    var uploading = state.attachments.some(function (a) { return a.uploading; });
    var has = $('input').value.trim().length > 0 || state.attachments.some(function (a) { return !a.uploading; });
    btn.disabled = !has || uploading;
  }

  function stopStreaming() {
    if (state.abortController) {
      try { state.abortController.abort(); } catch (e) { /* ignore */ }
    }
  }

  function applyToggles() {
    $('thinkBtn').classList.toggle('on', state.deepThink);
    $('thinkBtn').setAttribute('aria-pressed', String(state.deepThink));
    $('searchBtn').classList.toggle('on', state.search);
    $('searchBtn').setAttribute('aria-pressed', String(state.search));
  }

  /* ------------------------------------------------------------
   * SSE 消费
   * ------------------------------------------------------------ */
  async function consumeSSE(resp, onEvent) {
    var reader = resp.body.getReader();
    var decoder = new TextDecoder('utf-8');
    var buf = '';
    while (true) {
      var r = await reader.read();
      if (r.done) break;
      buf += decoder.decode(r.value, { stream: true });
      var idx;
      while ((idx = buf.indexOf('\n\n')) !== -1) {
        var raw = buf.slice(0, idx);
        buf = buf.slice(idx + 2);
        var lines = raw.split(/\r?\n/);
        for (var i = 0; i < lines.length; i++) {
          var line = lines[i].trim();
          if (line.indexOf('data:') !== 0) continue;
          var jsonStr = line.slice(5).trim();
          if (!jsonStr) continue;
          try { onEvent(JSON.parse(jsonStr)); } catch (e) { console.error('SSE 解析失败', e, jsonStr); }
        }
      }
    }
    var rest = buf.trim();
    if (rest.indexOf('data:') === 0) {
      try { onEvent(JSON.parse(rest.slice(5).trim())); } catch (e) { /* ignore */ }
    }
  }

  function scheduleFlush(ctx) {
    if (ctx.flushTimer) return;
    ctx.flushTimer = setTimeout(function () {
      ctx.flushTimer = null;
      flushPending(ctx);
    }, 50);
  }

  function flushPending(ctx) {
    var m = ctx.temp;
    var stick = isNearBottom();
    if (ctx.dirtyThink && ctx.refs.thinkBody) {
      ctx.refs.thinkBody.textContent = m.reasoning;
      ctx.refs.thinkBody.scrollTop = ctx.refs.thinkBody.scrollHeight;
      ctx.dirtyThink = false;
    }
    if (ctx.dirtyMd) {
      updateMd(ctx.refs, m);
      ctx.dirtyMd = false;
    }
    if (stick) scrollToBottom(true);
    updateScrollBottomBtn();
  }

  function ensureThinkStreaming(ctx) {
    if (!ctx.refs.think) createThinkBlock(ctx.refs, '', 'streaming');
  }

  function handleStreamEvent(p, ctx) {
    var m = ctx.temp;
    var refs = ctx.refs;
    switch (p.type) {
      case 'start': {
        if (p.conversation) upsertConversation(p.conversation, true);
        if (p.user_message && ctx.userMsg) {
          ctx.userMsg.id = p.user_message.id;
          ctx.userMsg.created_at = p.user_message.created_at;
          if (ctx.mode === 'edit') {
            ctx.userMsg.content = p.user_message.content;
            ctx.userMsg.attachments = p.user_message.attachments || [];
            var oldEl = $('messages').querySelector('.msg.user[data-id="temp-user"]');
            if (oldEl) oldEl.replaceWith(buildUserMessage(ctx.userMsg));
          } else {
            var el = $('messages').querySelector('.msg.user[data-id="temp-user"]');
            if (el) el.dataset.id = p.user_message.id;
          }
        }
        if (p.assistant_id) {
          ctx.assistantId = p.assistant_id;
          m.id = p.assistant_id;
          refs.el.dataset.id = p.assistant_id;
        }
        break;
      }
      case 'status': {
        if (p.stage === 'search_planning') {
          setSearchStatus(ctx, '正在规划搜索关键词…');
        } else {
          setSearchStatus(ctx, null);
          if (refs.thinkTitle && refs.thinkTitle.classList.contains('streaming')) {
            refs.thinkTitle.classList.remove('streaming');
            refs.thinkTitle.textContent = '已深度思考';
          }
        }
        break;
      }
      case 'search_queries': {
        var qs = p.queries || [];
        setSearchStatus(ctx, qs.length ? '正在搜索：' + qs.join('  ·  ') : '正在搜索…');
        break;
      }
      case 'sources': {
        var stickToBottom = isNearBottom();
        setSearchStatus(ctx, null);
        m.sources = p.sources || [];
        if (m.sources.length) {
          var fresh = createSourcesBlock(m.sources, false);
          if (refs.sources && refs.sources.parentNode) refs.sources.replaceWith(fresh);
          else refs.body.insertBefore(fresh, refs.md);
          refs.sources = fresh;
        } else {
          toast('联网搜索未获取到结果，将基于模型知识回答');
        }
        if (stickToBottom) scrollToBottom(true);
        break;
      }
      case 'reasoning': {
        var stickThink = isNearBottom();
        m.reasoning += p.delta;
        ensureThinkStreaming(ctx);
        if (stickThink) scrollToBottom(true);
        ctx.dirtyThink = true;
        scheduleFlush(ctx);
        break;
      }
      case 'content': {
        m.content += p.delta;
        if (refs.typing) { refs.typing.remove(); refs.typing = null; }
        ctx.dirtyMd = true;
        scheduleFlush(ctx);
        break;
      }
      case 'done': {
        if (p.message) {
          Object.assign(m, p.message);
          m.streaming = false;
          if (!m.sources) m.sources = [];
        }
        finishStream(ctx, 'done');
        if (p.conversation) upsertConversation(p.conversation, true);
        break;
      }
      case 'title': {
        if (p.conversation) upsertConversation(p.conversation, true);
        break;
      }
      case 'error': {
        finishStream(ctx, 'error', p.message || '生成失败，请稍后重试');
        break;
      }
      default:
        break;
    }
  }

  function finishStream(ctx, status, errMsg) {
    if (ctx.finished) return;
    ctx.finished = true;
    if (ctx.flushTimer) { clearTimeout(ctx.flushTimer); ctx.flushTimer = null; }

    var m = ctx.temp;
    var refs = ctx.refs;
    var isCurrent = state.abortController === ctx.controller;
    var stick = isCurrent ? isNearBottom() : false;

    setSearchStatus(ctx, null);
    if (refs.typing) { refs.typing.remove(); refs.typing = null; }

    if (refs.think) {
      var secs = Math.max(0.1, Math.round((Date.now() - ctx.startTime) / 100) / 10);
      refs.thinkTitle.classList.remove('streaming');
      refs.thinkTitle.textContent = '已深度思考（用时 ' + secs + ' 秒）';
      refs.think.classList.remove('expanded');
    }

    m.streaming = false;
    refs.el.classList.remove('streaming');

    if (status === 'done') {
      if (m.content) updateMd(refs, m);
      else if (m.reasoning) refs.md.classList.add('hidden');
      if (m.error) setErrorBox(refs, m.error);
    } else if (status === 'stopped') {
      if (m.content) updateMd(refs, m);
      else refs.md.classList.add('hidden');
      var note = document.createElement('div');
      note.className = 'stopped-note';
      note.textContent = '已停止生成';
      refs.body.appendChild(note);
    } else {
      if (m.content) updateMd(refs, m);
      else refs.md.classList.add('hidden');
      m.error = errMsg || '生成失败，请稍后重试';
      setErrorBox(refs, m.error);
    }

    var isLastAssistant = false;
    for (var i = state.messages.length - 1; i >= 0; i--) {
      if (state.messages[i].role === 'assistant') { isLastAssistant = state.messages[i] === m; break; }
    }
    addAssistantActions(refs, m, isLastAssistant && m.id !== 'temp-assistant');

    if (isCurrent) {
      setStreaming(false);
      if (stick) scrollToBottom(true);
      updateScrollBottomBtn();
      $('input').focus();
    }
  }

  /* ------------------------------------------------------------
   * 发送消息
   * ------------------------------------------------------------ */
  async function sendMessage(opts) {
    opts = opts || {};
    if (state.streaming) return;
    var mode = opts.mode || 'chat';
    var messageId = opts.messageId || null;
    var text = (opts.content !== undefined ? String(opts.content) : $('input').value).trim();
    var atts = (opts.attachments !== undefined ? opts.attachments.slice() : state.attachments.slice());

    if (mode !== 'regenerate') {
      if (!text && !atts.length) {
        if (mode === 'chat') toast('请输入消息内容');
        return;
      }
    }

    if (mode === 'chat') {
      $('input').value = '';
      autoGrow($('input'));
      state.attachments = [];
      renderAttachPreview();
    }

    // 确保会话存在
    var cid = state.currentId;
    if (!cid) {
      try {
        var conv = await api('/api/conversations', { method: 'POST', body: { model: state.model } });
        cid = conv.id;
        state.currentId = cid;
        state.messages = [];
        upsertConversation(conv, true);
        showView();
        history.replaceState(null, '', '#/chat/' + cid);
      } catch (e) {
        toast('创建对话失败：' + e.message);
        if (mode === 'chat') { $('input').value = text; autoGrow($('input')); }
        return;
      }
    }

    if (mode === 'edit' || mode === 'regenerate') {
      var idx = -1;
      for (var k = 0; k < state.messages.length; k++) {
        if (state.messages[k].id === messageId) { idx = k; break; }
      }
      if (idx >= 0) state.messages.splice(idx);
      renderAllMessages();
    }

    var userMsg;
    if (mode === 'chat' || mode === 'edit') {
      userMsg = {
        id: 'temp-user', role: 'user', content: text,
        attachments: atts.map(function (a) { return { id: a.id, name: a.name, size: a.size }; })
      };
      state.messages.push(userMsg);
      $('messages').appendChild(buildUserMessage(userMsg));
    } else {
      userMsg = state.messages[state.messages.length - 1] || null;
    }

    var temp = {
      id: 'temp-assistant', role: 'assistant', content: '', reasoning: '',
      sources: [], model: state.model, deep_think: state.deepThink, search: state.search,
      streaming: true
    };
    state.messages.push(temp);
    var refs = buildAssistantMessage(temp, false);
    $('messages').appendChild(refs.el);
    scrollToBottom(true);

    var controller = new AbortController();
    var ctx = {
      cid: cid, mode: mode, temp: temp, refs: refs, userMsg: userMsg,
      assistantId: 'temp-assistant', startTime: Date.now(),
      dirtyMd: false, dirtyThink: false, flushTimer: null,
      finished: false, controller: controller
    };

    state.abortController = controller;
    setStreaming(true);

    try {
      var resp = await fetch('/api/conversations/' + cid + '/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          content: text,
          model: state.model,
          deep_think: state.deepThink,
          search: state.search,
          attachments: atts.map(function (a) { return a.id; }),
          mode: mode,
          message_id: messageId
        }),
        signal: controller.signal
      });
      if (!resp.ok) {
        var detail = '请求失败（' + resp.status + '）';
        try {
          var data = await resp.json();
          if (data && data.detail) detail = typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail);
        } catch (e) { /* ignore */ }
        throw new Error(detail);
      }
      await consumeSSE(resp, function (payload) { handleStreamEvent(payload, ctx); });
      if (!ctx.finished) finishStream(ctx, 'done');
    } catch (err) {
      if (err && err.name === 'AbortError') {
        finishStream(ctx, 'stopped');
      } else {
        finishStream(ctx, 'error', (err && err.message) ? err.message : String(err));
      }
    }
  }

  function regenerateMessage(m) {
    if (state.streaming || !m || !m.id) return;
    sendMessage({ mode: 'regenerate', messageId: m.id, content: '', attachments: [] });
  }

  /* ------------------------------------------------------------
   * 编辑用户消息
   * ------------------------------------------------------------ */
  function startEditMessage(m) {
    if (state.streaming || !m) return;
    var el = null;
    var nodes = $('messages').querySelectorAll('.msg.user');
    for (var i = 0; i < nodes.length; i++) {
      if (nodes[i].dataset.id === m.id) { el = nodes[i]; break; }
    }
    if (!el) return;

    var editAtts = (m.attachments || []).map(function (a) { return Object.assign({}, a); });
    var box = document.createElement('div');
    box.className = 'msg user editing';
    box.dataset.id = m.id;

    var wrap = document.createElement('div');
    wrap.className = 'edit-box';
    var preview = document.createElement('div');
    preview.className = 'attach-preview';
    var ta = document.createElement('textarea');
    ta.value = m.content || '';
    ta.rows = 1;

    var actions = document.createElement('div');
    actions.className = 'edit-actions';
    var addBtn = document.createElement('button');
    addBtn.type = 'button';
    addBtn.className = 'btn btn-ghost';
    addBtn.innerHTML = ICONS.paperclip + '<span>添加文件</span>';
    addBtn.style.marginRight = 'auto';
    var fileInput = document.createElement('input');
    fileInput.type = 'file';
    fileInput.multiple = true;
    fileInput.hidden = true;
    var cancelBtn = document.createElement('button');
    cancelBtn.type = 'button';
    cancelBtn.className = 'btn btn-ghost';
    cancelBtn.textContent = '取消';
    var saveBtn = document.createElement('button');
    saveBtn.type = 'button';
    saveBtn.className = 'btn btn-primary';
    saveBtn.textContent = '发送';
    actions.appendChild(addBtn);
    actions.appendChild(fileInput);
    actions.appendChild(cancelBtn);
    actions.appendChild(saveBtn);

    function renderChips() {
      preview.innerHTML = '';
      editAtts.forEach(function (a, idx) {
        preview.appendChild(fileChip(a, {
          onRemove: function () { editAtts.splice(idx, 1); renderChips(); refreshSave(); }
        }));
      });
      preview.style.display = editAtts.length ? '' : 'none';
    }
    function refreshSave() {
      saveBtn.disabled = !(ta.value.trim() || editAtts.length);
    }
    function cancel() { renderAllMessages(); }
    function doSave() {
      if (saveBtn.disabled || state.streaming) return;
      sendMessage({
        mode: 'edit', messageId: m.id, content: ta.value,
        attachments: editAtts.map(function (a) { return a.id; })
      });
    }

    ta.addEventListener('input', function () { autoGrow(ta); refreshSave(); });
    ta.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.keyCode !== 229) {
        e.preventDefault();
        doSave();
      } else if (e.key === 'Escape') {
        e.preventDefault();
        cancel();
      }
    });
    addBtn.addEventListener('click', function () { fileInput.click(); });
    fileInput.addEventListener('change', async function () {
      var files = Array.prototype.slice.call(fileInput.files || []);
      fileInput.value = '';
      for (var j = 0; j < files.length; j++) {
        try {
          addBtn.disabled = true;
          var meta = await uploadFile(files[j]);
          editAtts.push(meta);
          renderChips();
          refreshSave();
        } catch (e) {
          toast('「' + files[j].name + '」上传失败：' + e.message);
        } finally {
          addBtn.disabled = false;
        }
      }
    });
    cancelBtn.addEventListener('click', cancel);
    saveBtn.addEventListener('click', doSave);

    wrap.appendChild(preview);
    wrap.appendChild(ta);
    wrap.appendChild(actions);
    box.appendChild(wrap);
    el.replaceWith(box);
    renderChips();
    refreshSave();
    ta.focus();
    ta.setSelectionRange(ta.value.length, ta.value.length);
    autoGrow(ta);
  }

  /* ------------------------------------------------------------
   * 事件绑定
   * ------------------------------------------------------------ */
  function bindEvents() {
    $('newChatBtn').addEventListener('click', newChat);
    $('brandLink').addEventListener('click', function (e) { e.preventDefault(); newChat(); });
    $('sidebarCollapse').addEventListener('click', toggleSidebar);
    $('menuBtn').addEventListener('click', toggleSidebar);
    $('sidebarMask').addEventListener('click', function () { setSidebarOpen(false); });
    $('themeToggle').addEventListener('click', toggleTheme);

    // 模型菜单
    $('modelBtn').addEventListener('click', function (e) { e.stopPropagation(); toggleModelMenu(); });
    document.addEventListener('click', function (e) {
      if (!$('modelPicker').contains(e.target)) toggleModelMenu(false);
    });
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') toggleModelMenu(false);
    });

    // 输入框
    var input = $('input');
    input.addEventListener('input', function () {
      autoGrow(input);
      updateSendBtn();
    });
    input.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.keyCode !== 229) {
        e.preventDefault();
        if (!state.streaming) sendMessage();
      }
    });
    $('composer').addEventListener('click', function (e) {
      if (e.target === $('composer')) input.focus();
    });

    // 发送 / 停止
    $('sendBtn').addEventListener('click', function () {
      if (state.streaming) stopStreaming();
      else sendMessage();
    });

    // 深度思考 / 联网搜索
    $('thinkBtn').addEventListener('click', function () {
      state.deepThink = !state.deepThink;
      LS.set('whp.deepThink', state.deepThink ? '1' : '0');
      applyToggles();
    });
    $('searchBtn').addEventListener('click', function () {
      state.search = !state.search;
      LS.set('whp.search', state.search ? '1' : '0');
      applyToggles();
    });

    // 附件
    $('attachBtn').addEventListener('click', function () { $('fileInput').click(); });
    $('fileInput').addEventListener('change', function () {
      var files = Array.prototype.slice.call($('fileInput').files || []);
      $('fileInput').value = '';
      if (files.length) handleFilesPicked(files);
    });

    // 推荐问题
    $('suggestions').addEventListener('click', function (e) {
      var btn = e.target.closest('.suggestion');
      if (!btn || state.streaming) return;
      sendMessage({ content: btn.dataset.prompt || '', attachments: [] });
    });

    // 导出
    $('exportBtn').addEventListener('click', function () {
      if (!state.currentId) return;
      window.location.href = '/api/conversations/' + state.currentId + '/export';
    });

    // 聊天区委托：代码块复制 / 用户消息操作
    $('messages').addEventListener('click', function (e) {
      var copyBtn = e.target.closest('.code-copy');
      if (copyBtn) {
        var code = copyBtn.closest('.code-block').querySelector('pre code');
        if (code) {
          var label = copyBtn.querySelector('span');
          if (navigator.clipboard && window.isSecureContext) {
            navigator.clipboard.writeText(code.textContent).catch(function () { /* ignore */ });
          } else {
            var tmp = document.createElement('textarea');
            tmp.value = code.textContent;
            tmp.style.position = 'fixed';
            tmp.style.opacity = '0';
            document.body.appendChild(tmp);
            tmp.select();
            document.execCommand('copy');
            tmp.remove();
          }
          copyBtn.classList.add('copied');
          if (label) label.textContent = '已复制';
          setTimeout(function () {
            copyBtn.classList.remove('copied');
            if (label) label.textContent = '复制';
          }, 1600);
        }
        return;
      }

      var act = e.target.closest('.act-btn[data-act]');
      if (act) {
        var msgEl = act.closest('.msg');
        if (!msgEl) return;
        var mid = msgEl.dataset.id;
        var m = null;
        for (var i = 0; i < state.messages.length; i++) {
          if (state.messages[i].id === mid) { m = state.messages[i]; break; }
        }
        if (!m) return;
        if (act.dataset.act === 'edit') startEditMessage(m);
        else if (act.dataset.act === 'copy') copyText(m.content || '');
      }
    });

    // 滚动
    $('chat').addEventListener('scroll', updateScrollBottomBtn);
    $('scrollBottomBtn').addEventListener('click', function () {
      $('chat').scrollTo({ top: $('chat').scrollHeight, behavior: 'smooth' });
    });

    // 路由
    window.addEventListener('hashchange', function () {
      if (state.streaming) return;
      var m = location.hash.match(/^#\/chat\/([a-f0-9]+)$/i);
      if (m && m[1] !== state.currentId) openConversation(m[1]);
      else if (!m && state.currentId !== null) newChat();
    });
  }

  /* ------------------------------------------------------------
   * 初始化
   * ------------------------------------------------------------ */
  async function init() {
    applyTheme();
    applyToggles();
    if (LS.get('whp.sidebarCollapsed', '0') === '1' && !isMobile()) {
      document.body.classList.add('sidebar-collapsed');
    }
    bindEvents();
    renderAttachPreview();
    updateSendBtn();
    await loadModels();
    await loadConversations();
    routeFromHash();
    autoGrow($('input'));
    $('input').focus();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
