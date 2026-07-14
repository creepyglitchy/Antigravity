// Global variables
let activeEditor = null;
let activeSplitEditor = null;
let openTabs = [];
let activeTabPath = null;
let isSplitActive = false;
let fileIndex = [];
let latestPatchesText = "";
window._creationBlocks = [];
window._activeCreationPreviewIndex = 0;
window._streamCreatedFiles = [];
window._streamCreatedFileSet = new Set();
const API_BASE = (() => {
  try {
    if (window.location && window.location.hostname) {
      return `${window.location.protocol}//${window.location.host}`;
    }
  } catch (e) {}
  return 'http://127.0.0.1:5000';
})();

function apiUrl(path) {
  return `${API_BASE}${path}`;
}

async function safeFetch(path, options) {
  const res = await fetch(apiUrl(path), options);
  if (!res.ok && res.status === 0) {
    throw new Error('Backend unavailable');
  }
  return res;
}

function stripInlineCreationEnd(line) {
  const match = (line || '').match(/\}\}[A-Za-z0-9_.+-]+\.end\b/i);
  if (!match || match.index === undefined) return { line: line || '', found: false };
  return { line: (line || '').slice(0, match.index), found: true };
}

function sanitizeCodeForEditor(text) {
  if (!text) return '';
  const normalized = text.replace(/\r\n/g, '\n').replace(/\r/g, '\n');
  const lines = normalized.split('\n');
  const cleaned = [];

  for (const rawLine of lines) {
    const trimmed = rawLine.trim();
    if (trimmed.startsWith('```')) continue;
    if (/^[A-Za-z0-9_.+-]+(?:\s+(?:file|filename|path)\s*=\s*[^\s`{]+)?\s*\{\{\s*$/i.test(trimmed)) continue;
    if (/^(SEARCH>>:|REPLACE>>:)\s*$/i.test(trimmed)) continue;
    if (trimmed === '#++#++#' || trimmed === '+##+##+') continue;

    const { line, found } = stripInlineCreationEnd(rawLine);
    if (found) {
      if (line.trim()) cleaned.push(line.replace(/\s+$/, ''));
      break;
    }
    cleaned.push(rawLine);
  }

  return cleaned.join('\n');
}

// Monaco configuration
require.config({ paths: { vs: 'https://cdnjs.cloudflare.com/ajax/libs/monaco-editor/0.39.0/min/vs' } });

require(['vs/editor/editor.main'], function () {
  const isBlack = localStorage.getItem('theme') === 'black';
  if (isBlack) {
    document.body.classList.add('theme-black');
  }

  activeEditor = monaco.editor.create(document.getElementById('monacoEditorPane'), {
    value: '// Select a file from the explorer or create a new one\n',
    language: 'javascript',
    theme: isBlack ? 'hc-black' : 'vs-dark',
    automaticLayout: true,
    fontSize: 13,
    minimap: { enabled: true },
    scrollbar: { verticalScrollbarSize: 8, horizontalScrollbarSize: 8 },
    stickyScroll: { enabled: true }
  });

  let saveTimeout;
  activeEditor.onDidChangeModelContent(() => {
    if (activeTabPath) {
      const tab = openTabs.find(t => t.path === activeTabPath);
      if (tab) {
        tab.content = activeEditor.getValue();
        updateHtmlRunButton();
        clearTimeout(saveTimeout);
        saveTimeout = setTimeout(() => { saveFile(activeTabPath, tab.content); }, 1500);
      }
    }
  });

  loadAIConfig();
  refreshFileTree();
  refreshCheckpoints();
  setupResizers();
  setupKeyboardShortcuts();
});

// ==================== THEME TOGGLE ====================
function toggleTheme() {
  const isBlack = document.body.classList.toggle('theme-black');
  localStorage.setItem('theme', isBlack ? 'black' : 'dark');
  const targetTheme = isBlack ? 'hc-black' : 'vs-dark';
  if (activeEditor) {
    monaco.editor.setTheme(targetTheme);
  }
  if (activeSplitEditor) {
    monaco.editor.setTheme(targetTheme);
  }
}

// ==================== RESIZERS ====================
function setupResizers() {
  const leftPanel = document.getElementById('leftPanel');
  const rightPanel = document.getElementById('rightPanel');
  const bottomPanel = document.getElementById('bottomPanel');
  const resizerL = document.getElementById('resizerL');
  const resizerR = document.getElementById('resizerR');
  const resizerB = document.getElementById('resizerB');

  function dragL(e) {
    if (e.clientX > 100 && e.clientX < 500) {
      leftPanel.style.width = e.clientX + 'px';
      if (activeEditor) activeEditor.layout();
      if (activeSplitEditor) activeSplitEditor.layout();
    }
  }

  function dragR(e) {
    const w = window.innerWidth - e.clientX;
    if (w > 200 && w < 800) {
      rightPanel.style.width = w + 'px';
      if (activeEditor) activeEditor.layout();
      if (activeSplitEditor) activeSplitEditor.layout();
    }
  }

  function dragB(e) {
    const h = window.innerHeight - e.clientY;
    if (h > 80 && h < 600) {
      bottomPanel.style.height = h + 'px';
      if (activeEditor) activeEditor.layout();
      if (activeSplitEditor) activeSplitEditor.layout();
    }
  }

  resizerL.addEventListener('mousedown', (e) => {
    e.preventDefault();
    document.body.style.cursor = 'col-resize';
    document.body.style.userSelect = 'none';
    resizerL.classList.add('active');
    const onMouseMove = (evt) => dragL(evt);
    const onMouseUp = () => {
      document.body.style.cursor = '';
      document.body.style.userSelect = '';
      resizerL.classList.remove('active');
      document.removeEventListener('mousemove', onMouseMove);
    };
    document.addEventListener('mousemove', onMouseMove);
    document.addEventListener('mouseup', onMouseUp, { once: true });
  });

  resizerR.addEventListener('mousedown', (e) => {
    e.preventDefault();
    document.body.style.cursor = 'col-resize';
    document.body.style.userSelect = 'none';
    resizerR.classList.add('active');
    const onMouseMove = (evt) => dragR(evt);
    const onMouseUp = () => {
      document.body.style.cursor = '';
      document.body.style.userSelect = '';
      resizerR.classList.remove('active');
      document.removeEventListener('mousemove', onMouseMove);
    };
    document.addEventListener('mousemove', onMouseMove);
    document.addEventListener('mouseup', onMouseUp, { once: true });
  });

  resizerB.addEventListener('mousedown', (e) => {
    e.preventDefault();
    document.body.style.cursor = 'row-resize';
    document.body.style.userSelect = 'none';
    resizerB.classList.add('active');
    const onMouseMove = (evt) => dragB(evt);
    const onMouseUp = () => {
      document.body.style.cursor = '';
      document.body.style.userSelect = '';
      resizerB.classList.remove('active');
      document.removeEventListener('mousemove', onMouseMove);
    };
    document.addEventListener('mousemove', onMouseMove);
    document.addEventListener('mouseup', onMouseUp, { once: true });
  });
}

// ==================== FILE TREE ====================
async function refreshFileTree() {
  try {
    const res = await safeFetch('/api/files/tree');
    const tree = await res.json();
    const gitRes = await safeFetch('/api/git/status');
    const gitStatus = await gitRes.json();
    const gitMap = {};
    gitStatus.forEach(s => { gitMap[s.path] = s.status; });

    fileIndex = [];
    const container = document.getElementById('fileTreeContainer');
    container.innerHTML = '';
    renderTreeNodes(tree, container, 0, gitMap);
  } catch (err) { logToConsole("Error loading file tree: " + err, "error"); }
}

function renderTreeNodes(nodes, container, depth, gitMap) {
  nodes.forEach(node => {
    if (node.type === 'file') fileIndex.push(node.path);
    const div = document.createElement('div');
    div.className = 'tree-node';
    if (node.path === activeTabPath) div.classList.add('active');

    const indent = document.createElement('span');
    indent.className = 'tree-indent';
    indent.style.width = (depth * 14) + 'px';
    div.appendChild(indent);

    const icon = document.createElement('span');
    icon.className = 'node-icon';
    icon.innerHTML = node.type === 'dir' ? '<i class="fa-solid fa-folder" style="color:#ecc94b;"></i>' : getFileIcon(node.name);
    div.appendChild(icon);

    const nameSpan = document.createElement('span');
    nameSpan.textContent = node.name;

    const gitState = gitMap[node.path];
    if (gitState) {
      const gitBadge = document.createElement('span');
      gitBadge.style.cssText = 'font-size:9px;margin-left:6px;padding:1px 4px;border-radius:3px;';
      if (gitState.includes('M')) { gitBadge.style.background = 'rgba(245,158,11,0.2)'; gitBadge.style.color = '#f59e0b'; gitBadge.textContent = 'M'; }
      else if (gitState.includes('?')) { gitBadge.style.background = 'rgba(16,185,129,0.2)'; gitBadge.style.color = '#10b981'; gitBadge.textContent = 'U'; }
      nameSpan.appendChild(gitBadge);
    }
    div.appendChild(nameSpan);
    div.onclick = () => { if (node.type === 'file') openFile(node.path); };
    container.appendChild(div);
  });
}

function getFileIcon(filename) {
  const ext = filename.split('.').pop().toLowerCase();
  const icons = {
    py: '<i class="fa-brands fa-python" style="color:#38bdf8;"></i>',
    js: '<i class="fa-brands fa-js" style="color:#facc15;"></i>',
    ts: '<i class="fa-brands fa-square-js" style="color:#60a5fa;"></i>',
    html: '<i class="fa-solid fa-code" style="color:#f97316;"></i>',
    css: '<i class="fa-solid fa-wand-magic-sparkles" style="color:#ec4899;"></i>',
    json: '<i class="fa-solid fa-cube" style="color:#a78bfa;"></i>',
    md: '<i class="fa-solid fa-file-lines" style="color:#94a3b8;"></i>'
  };
  return icons[ext] || '<i class="fa-solid fa-file" style="color:#94a3b8;"></i>';
}

function updateHtmlRunButton() {
  const btn = document.getElementById('runHtmlBtn');
  const reloadBtn = document.getElementById('reloadFileBtn');
  const copyPathBtn = document.getElementById('copyPathBtn');
  const meta = document.getElementById('editorFileMeta');
  if (!btn) return;
  const isHtml = !!activeTabPath && activeTabPath.toLowerCase().endsWith('.html');
  btn.style.display = isHtml ? 'inline-flex' : 'none';
  btn.disabled = !isHtml;
  if (reloadBtn) reloadBtn.disabled = !activeTabPath;
  if (copyPathBtn) copyPathBtn.disabled = !activeTabPath;
  if (meta) {
    const tab = openTabs.find(t => t.path === activeTabPath);
    const code = activeEditor && activeTabPath ? activeEditor.getValue() : (tab ? tab.content : '');
    const lineCount = code ? code.split('\n').length : 0;
    meta.textContent = activeTabPath ? `${activeTabPath} · ${lineCount} lines` : 'No file open';
  }
}

// ==================== FILE OPERATIONS ====================
async function openFile(relPath) {
  let tab = openTabs.find(t => t.path === relPath);
  if (!tab) {
    try {
      const res = await safeFetch('/api/files/read', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ path: relPath }) });
      const data = await res.json();
      if (data.error) throw new Error(data.error);
      const sanitizedContent = sanitizeCodeForEditor(data.content);
      tab = { path: relPath, name: relPath.split('/').pop(), content: sanitizedContent, originalContent: sanitizedContent };
      openTabs.push(tab);
    } catch (err) { logToConsole("Failed to open file: " + err, "error"); return; }
  }
  activeTabPath = relPath;
  updateEditorTabs();
  const ext = relPath.split('.').pop();
  const langMap = { py: 'python', html: 'html', css: 'css', json: 'json' };
  const lang = langMap[ext] || 'javascript';
  const model = monaco.editor.createModel(tab.content, undefined, monaco.Uri.file(relPath));
  activeEditor.setModel(model);
  document.getElementById('editorBreadcrumbs').innerHTML = `<span>workspace</span> <i class="fa-solid fa-chevron-right"></i> <span>${relPath.replace(/\//g, ' > ')}</span>`;
  document.querySelectorAll('.tree-node').forEach(el => { el.classList.remove('active'); if (el.textContent.includes(tab.name)) el.classList.add('active'); });
  updateHtmlRunButton();
}

async function saveFile(relPath, content) {
  try {
    await safeFetch('/api/files/save', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ path: relPath, content }) });
    refreshFileTree();
  } catch (err) { logToConsole("Save error: " + err, "error"); }
}

function updateEditorTabs() {
  const container = document.getElementById('editorTabs');
  container.innerHTML = '';
  openTabs.forEach(tab => {
    const div = document.createElement('div');
    div.className = 'tab';
    if (tab.path === activeTabPath) div.classList.add('active');
    div.innerHTML = `<span>${tab.name}</span><span class="tab-close" onclick="closeTab('${tab.path}', event)"><i class="fa-solid fa-xmark"></i></span>`;
    div.onclick = () => openFile(tab.path);
    container.appendChild(div);
  });
}

function closeTab(relPath, e) {
  if (e) e.stopPropagation();
  openTabs = openTabs.filter(t => t.path !== relPath);
  if (activeTabPath === relPath) {
    if (openTabs.length > 0) openFile(openTabs[0].path);
    else { activeTabPath = null; activeEditor.setValue('// Select a file from the explorer\n'); document.getElementById('editorBreadcrumbs').innerHTML = '<span>workspace</span> <i class="fa-solid fa-chevron-right"></i> <span>no file open</span>'; }
  }
  updateEditorTabs();
  updateHtmlRunButton();
}

function createNewFilePrompt() {
  const name = prompt("Enter path for new file or folder (e.g. hello.py or src/utils/):");
  if (!name) return;
  safeFetch('/api/files/create', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ path: name, is_dir: name.endsWith('/') }) })
    .then(r => r.json()).then(d => { if (d.success) { refreshFileTree(); if (!name.endsWith('/')) openFile(name); } else alert("Error: " + d.error); });
}

// ==================== TERMINAL ====================
async function handleTerminalCommand(e) {
  if (e.key === 'Enter') {
    const input = document.getElementById('terminalInput');
    const cmd = input.value.trim();
    if (!cmd) return;
    input.value = '';
    const out = document.getElementById('terminalConsole');
    out.innerHTML += `<span style="color:var(--accent);font-weight:bold;">$ ${escapeHtml(cmd)}</span><br>`;
    out.scrollTop = out.scrollHeight;
    try {
      const res = await safeFetch('/api/terminal/run', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ command: cmd }) });
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value);
        const lines = buffer.split('\n\n');
        buffer = lines.pop();
        for (const line of lines) {
          if (line.startsWith('data: ')) {
            try {
              const d = JSON.parse(line.substring(6));
              if (d.event === 'output') out.innerHTML += escapeHtml(d.text).replace(/\n/g, '<br>');
              else if (d.event === 'end') out.innerHTML += `<span style="color:var(--success);">Finished (code ${d.code})</span><br>`;
              else if (d.event === 'error') out.innerHTML += `<span style="color:var(--danger);">Error: ${escapeHtml(d.text)}</span><br>`;
              out.scrollTop = out.scrollHeight;
            } catch(e) {}
          }
        }
      }
    } catch (err) { out.innerHTML += `<span style="color:var(--danger);">Failed: ${escapeHtml(err)}</span><br>`; }
  }
}

// ==================== MARKDOWN RENDERER ====================
function isHiddenAiMarkerLine(line) {
  const trimmed = (line || '').trim();
  if (!trimmed) return false;
  if (/^[A-Za-z0-9_.+-]+(?:\s+(?:file|filename|path)\s*=\s*[^\s`{]+)?\s*\{\{\s*$/i.test(trimmed)) return true;
  if (/^\}\}[A-Za-z0-9_.+-]+\.end\s*$/i.test(trimmed)) return true;
  if (/^(SEARCH>>:|REPLACE>>:)\s*$/i.test(trimmed)) return true;
  return trimmed === '#++#++#' || trimmed === '+##+##+';
}

function stripHiddenAiMarkers(text) {
  return sanitizeCodeForEditor(text)
    .split('\n')
    .filter(line => !isHiddenAiMarkerLine(line))
    .join('\n');
}

function renderMarkdownToHTML(text) {
  if (!text) return '';
  let html = escapeHtml(stripHiddenAiMarkers(text));

  html = html.replace(/```(\w*)\n?([\s\S]*?)```/g, function(match, lang, code) {
    return '<div class="code-block-wrapper"><div class="code-block-header"><span class="code-lang-badge">' + (lang || 'code') + '</span><button class="code-copy-btn" onclick="copyCodeBlock(this)"><i class="fa-solid fa-copy"></i></button></div><pre class="code-block"><code>' + stripHiddenAiMarkers(code).trim() + '</code></pre></div>';
  });

  html = html.replace(/`([^`]+)`/g, '<code>$1</code>');
  html = html.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
  html = html.replace(/\*(.+?)\*/g, '<em>$1</em>');

  let lines = html.split('\n');
  let inCodeBlock = false;
  let inList = false;
  let listType = '';
  let result = [];

  for (let i = 0; i < lines.length; i++) {
    let line = lines[i];

    if (line.includes('<div class="code-block-wrapper">')) { inCodeBlock = true; result.push(line); continue; }
    if (line.includes('</div>') && inCodeBlock) { inCodeBlock = false; result.push(line); continue; }
    if (inCodeBlock) { result.push(line); continue; }

    if (isHiddenAiMarkerLine(line)) continue;

    if (/^### (.+)$/.test(line)) { if (inList) { result.push(listType === 'ul' ? '</ul>' : '</ol>'); inList = false; } result.push('<h4>' + line.replace(/^### (.+)$/, '$1') + '</h4>'); continue; }
    if (/^## (.+)$/.test(line)) { if (inList) { result.push(listType === 'ul' ? '</ul>' : '</ol>'); inList = false; } result.push('<h3>' + line.replace(/^## (.+)$/, '$1') + '</h3>'); continue; }
    if (/^# (.+)$/.test(line)) { if (inList) { result.push(listType === 'ul' ? '</ul>' : '</ol>'); inList = false; } result.push('<h2>' + line.replace(/^# (.+)$/, '$1') + '</h2>'); continue; }

    if (/^---$/.test(line.trim())) { if (inList) { result.push(listType === 'ul' ? '</ul>' : '</ol>'); inList = false; } result.push('<hr>'); continue; }

    if (/^[\-\*]\s+(.+)$/.test(line)) {
      if (!inList || listType !== 'ul') { if (inList) result.push(listType === 'ul' ? '</ul>' : '</ol>'); result.push('<ul>'); inList = true; listType = 'ul'; }
      result.push('<li>' + line.replace(/^[\-\*]\s+(.+)$/, '$1') + '</li>'); continue;
    }
    if (/^\d+\.\s+(.+)$/.test(line)) {
      if (!inList || listType !== 'ol') { if (inList) result.push(listType === 'ul' ? '</ul>' : '</ol>'); result.push('<ol>'); inList = true; listType = 'ol'; }
      result.push('<li>' + line.replace(/^\d+\.\s+(.+)$/, '$1') + '</li>'); continue;
    }

    if (inList) { result.push(listType === 'ul' ? '</ul>' : '</ol>'); inList = false; listType = ''; }

    if (/^&gt;\s?(.+)$/.test(line)) { result.push('<blockquote>' + line.replace(/^&gt;\s?(.+)$/, '$1') + '</blockquote>'); continue; }

    line = line.replace(/(?:# file:\s*)([\w\/\.\-]+\.\w+)/g, '<span class="file-path-badge"><i class="fa-solid fa-file-code"></i> $1</span>');
    line = line.replace(/\[([^\]]+)\]\(([^)]+)\)/g, '<a href="$2" target="_blank">$1</a>');

    if (line.trim() === '') { result.push('<br>'); continue; }
    result.push('<p>' + line + '</p>');
  }

  if (inList) { result.push(listType === 'ul' ? '</ul>' : '</ol>'); }

  html = result.join('\n');
  html = html.replace(/<p>\s*<\/p>/g, '').replace(/<p><br><\/p>/g, '<br>');
  return html;
}

function copyCodeBlock(button) {
  const code = button.closest('.code-block-wrapper').querySelector('code').textContent;
  navigator.clipboard.writeText(code).then(() => { button.innerHTML = '<i class="fa-solid fa-check"></i>'; setTimeout(() => { button.innerHTML = '<i class="fa-solid fa-copy"></i>'; }, 2000); });
}

function copyActiveFilePath() {
  if (!activeTabPath) return;
  navigator.clipboard.writeText(activeTabPath).then(() => { logToConsole("Copied file path: " + activeTabPath, "success"); });
}

function reloadActiveFile() {
  if (!activeTabPath) return;
  const path = activeTabPath;
  openTabs = openTabs.filter(t => t.path !== path);
  openFile(path);
}

function copyCreationPreviewCode(index) {
  const block = (window._creationBlocks || [])[index];
  if (!block) return;
  navigator.clipboard.writeText(sanitizeCodeForEditor(block.code)).then(() => {
    logToConsole("Copied preview code for " + block.file_path, "success");
  });
}

// ==================== AI CHAT ====================
async function sendAIChatMessage() {
  const input = document.getElementById('aiMessageInput');
  const message = input.value.trim();
  if (!message) return;
  input.value = '';
  input.style.height = '60px';

  const thread = document.getElementById('chatThread');
  thread.innerHTML += `<div class="chat-message-wrapper user-wrapper"><div class="chat-avatar user-avatar"><i class="fa-solid fa-user"></i></div><div class="chat-bubble-enhanced user-bubble"><div class="chat-message-text"><p>${escapeHtml(message)}</p></div><div class="chat-timestamp">${getCurrentTime()}</div></div></div>`;

  const aiMsgId = 'ai-' + Date.now();
  thread.innerHTML += `<div class="chat-message-wrapper ai-wrapper" id="${aiMsgId}"><div class="chat-avatar ai-avatar"><i class="fa-solid fa-robot"></i></div><div class="chat-bubble-enhanced ai-bubble"><div class="thinking-indicator"><span class="thinking-dot"></span><span class="thinking-dot"></span><span class="thinking-dot"></span></div></div></div>`;

  const scrollArea = document.getElementById('chatScrollArea');
  scrollArea.scrollTop = scrollArea.scrollHeight;
  document.getElementById('statusDot').className = 'status-dot thinking';
  document.getElementById('statusText').textContent = 'Generating...';
  window._streamCreatedFiles = [];
  window._streamCreatedFileSet = new Set();

  try {
    const res = await safeFetch('/api/ai/chat', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ message, active_file: activeTabPath || '' }) });
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let rawMarkdown = "";
    let buffer = "";

    const aiBubble = document.getElementById(aiMsgId).querySelector('.ai-bubble');
    aiBubble.innerHTML = '<div class="chat-message-text"><div class="assistant-status">Working on file operations...</div></div>';
    const contentDiv = aiBubble.querySelector('.chat-message-text');

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value);
      const lines = buffer.split('\n\n');
      buffer = lines.pop();
      for (const line of lines) {
        if (line.startsWith('data: ')) {
          try {
            const data = JSON.parse(line.substring(6));
            if (data.error) {
              contentDiv.innerHTML += `<span class="chat-error">${escapeHtml(data.error)}</span>`;
            } else if (data.event === 'file_started') {
              if (!window._streamCreatedFileSet.has(data.file_path)) {
                window._streamCreatedFileSet.add(data.file_path);
                window._streamCreatedFiles.push(data.file_path);
              }
              thread.innerHTML += `<div class="system-message info-message"><i class="fa-solid fa-file-circle-plus"></i> Creating <span style="cursor:pointer;text-decoration:underline;color:var(--accent);" onclick="openFile(${JSON.stringify(data.file_path)})">${escapeHtml(data.file_path)}</span></div>`;
              refreshFileTree();
            } else if (data.event === 'file_saved') {
              if (!window._streamCreatedFileSet.has(data.file_path)) {
                window._streamCreatedFileSet.add(data.file_path);
                window._streamCreatedFiles.push(data.file_path);
              }
              thread.innerHTML += `<div class="system-message success-message"><i class="fa-solid fa-circle-check"></i> Saved <span style="cursor:pointer;text-decoration:underline;color:var(--accent);" onclick="openFile(${JSON.stringify(data.file_path)})">${escapeHtml(data.file_path)}</span></div>`;
              refreshFileTree();
              refreshCheckpoints();
              if (data.open_preview) {
                openFile(data.file_path);
              }
            } else if (data.event === 'final_copy') {
              rawMarkdown = data.text;
              contentDiv.innerHTML = renderMarkdownToHTML(rawMarkdown);
            } else if (data.text) {
              rawMarkdown += data.text;
              contentDiv.innerHTML = renderMarkdownToHTML(rawMarkdown);
            }
            scrollArea.scrollTop = scrollArea.scrollHeight;
          } catch(e) {}
        }
      }
    }

    if (!rawMarkdown.trim()) {
      contentDiv.innerHTML = '<div class="assistant-status">No response returned.</div>';
    } else {
      contentDiv.innerHTML = renderMarkdownToHTML(rawMarkdown);
    }

    aiBubble.innerHTML += `<div class="chat-timestamp">${getCurrentTime()}</div>`;
    latestPatchesText = rawMarkdown;

    console.log("RAW MARKDOWN:", rawMarkdown);
    console.log("Has fenced code block:", rawMarkdown.includes('```'));

    // CHECK FOR CREATION BLOCKS FIRST
    const streamedFiles = window._streamCreatedFiles || [];
    const hasStreamCreatedFiles = streamedFiles.length > 0;

    const localCreationBlocks = parseCreationBlocksLocally(rawMarkdown);
    const creationBlocks = localCreationBlocks.length > 0 ? localCreationBlocks : await checkCreationBlocks(rawMarkdown);
    console.log("Creation blocks:", creationBlocks);

    if (!hasStreamCreatedFiles && creationBlocks && creationBlocks.length > 0) {
      showCreationPreview(creationBlocks);
    }
    // THEN CHECK FOR PATCHES
    else if ((rawMarkdown.includes("SEARCH>>:") && rawMarkdown.includes("REPLACE>>:")) ||
             (rawMarkdown.includes("<<<<<<< SEARCH") && rawMarkdown.includes(">>>>>>> REPLACE"))) {
      previewProposedPatches(rawMarkdown);
    }
    // SHOW ERROR IF USER ASKED TO CREATE BUT NO BLOCKS FOUND
    else if (message.toLowerCase().includes('create') ||
             message.toLowerCase().includes('new file') ||
             message.toLowerCase().includes('make')) {
      thread.innerHTML += `
        <div class="system-message error-message">
          <i class="fa-solid fa-circle-xmark"></i>
          <strong>File creation failed!</strong> The AI didn't include valid creation markers.<br>
          <span style="font-size:10px;">Required: <code>html{{</code> ... <code>}}html.end</code></span>
        </div>`;
    }

    addChatActions(document.getElementById(aiMsgId), rawMarkdown || 'file-operations-only');

  } catch (err) {
    document.getElementById(aiMsgId).querySelector('.ai-bubble').innerHTML = `<div class="chat-error">Failed: ${escapeHtml(err.message)}</div><div class="chat-timestamp">${getCurrentTime()}</div>`;
  } finally {
    document.getElementById('statusDot').className = 'status-dot online';
    document.getElementById('statusText').textContent = 'Ready';
    refreshCheckpoints();
  }
}

function addChatActions(wrapper, fullText) {
  const bubble = wrapper.querySelector('.ai-bubble');
  const div = document.createElement('div');
  div.className = 'chat-actions-row';

  const copyBtn = document.createElement('button');
  copyBtn.className = 'btn chat-action-btn';
  copyBtn.innerHTML = '<i class="fa-solid fa-copy"></i> Copy';
  copyBtn.onclick = () => {
    navigator.clipboard.writeText(fullText).then(() => {
      copyBtn.innerHTML = '<i class="fa-solid fa-check"></i> Copied!';
      setTimeout(() => { copyBtn.innerHTML = '<i class="fa-solid fa-copy"></i> Copy'; }, 2000);
    });
  };
  div.appendChild(copyBtn);
  bubble.appendChild(div);
}

function handleChatKeydown(event) {
  if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); sendAIChatMessage(); }
  setTimeout(() => { const ta = document.getElementById('aiMessageInput'); ta.style.height = 'auto'; ta.style.height = Math.min(ta.scrollHeight, 200) + 'px'; }, 0);
}

async function startNewChat() {
  await safeFetch('/api/ai/session/reset', { method: 'POST' });
  document.getElementById('chatThread').innerHTML = '<div class="system-message info-message"><i class="fa-solid fa-circle-info"></i> New chat session started.</div>';
  document.getElementById('patchPreviewContainer').style.display = 'none';
  const creationTabs = document.getElementById('creationPreviewTabs');
  if (creationTabs) {
    creationTabs.innerHTML = '';
    creationTabs.style.display = 'none';
  }
  window._creationBlocks = [];
  window._activeCreationPreviewIndex = 0;
  window._streamCreatedFiles = [];
  window._streamCreatedFileSet = new Set();
  updateHtmlRunButton();
  logToConsole("New chat started", "info");
}

// ==================== CREATION BLOCKS ====================

async function checkCreationBlocks(text) {
  try {
    const res = await safeFetch('/api/ai/parse_creation_blocks', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text: text })
    });
    if (!res.ok) {
      console.error("Parse creation blocks failed:", res.status);
      return parseCreationBlocksLocally(text);
    }
    const data = await res.json();
    if (Array.isArray(data) && data.length > 0) return data;
    return parseCreationBlocksLocally(text);
  } catch(e) {
    console.error('Error parsing creation blocks:', e);
    return parseCreationBlocksLocally(text);
  }
}

function parseCreationBlocksLocally(text) {
  if (!text) return [];
  const cleaned = text.replace(/\r\n/g, '\n').replace(/\r/g, '\n');
  const lines = cleaned.split('\n');
  const blocks = [];
  let currentFile = '';
  let currentLanguage = '';
  let collecting = false;
  let currentCode = [];

  function pushBlock() {
    const language = (currentLanguage || (currentFile.split('.').pop() || 'text')).toLowerCase();
    const code = currentCode.join('\n').trim();
    if (code.length > 5) {
      blocks.push({
        file_path: currentFile || `generated_${blocks.length + 1}${languageToExtensionLocally(language)}`,
        code: normalizeCreationCodeLocally(currentFile || '', code),
        language: language
      });
    }
  }

  for (let i = 0; i < lines.length; i++) {
    const raw = lines[i];
    const trimmed = raw.trim();

    // Check start marker
    const startMatch = trimmed.match(/^([A-Za-z0-9_.+-]+)(?:\s+(?:file|filename|path)\s*=\s*([^\s`{]+))?\s*\{\{\s*$/i);
    if (startMatch) {
      if (collecting) {
        pushBlock();
      }
      currentLanguage = (startMatch[1] || '').trim().toLowerCase();
      currentFile = (startMatch[2] || '').trim().replace(/[`\*\#\[\]\(\)]/g, '');
      currentCode = [];
      collecting = true;
      continue;
    }

    // Check end marker
    if (collecting) {
      const endMatch = trimmed.match(/^\s*\}\}([A-Za-z0-9_.+-]+)\.end\s*$/i);
      if (endMatch && endMatch[1].toLowerCase() === currentLanguage) {
        pushBlock();
        collecting = false;
        currentFile = '';
        currentLanguage = '';
        currentCode = [];
        continue;
      }
    }

    if (!collecting) continue;
    currentCode.push(raw);
  }

  if (collecting) pushBlock();
  return blocks;
}

function normalizeCreationCodeLocally(filePath, code) {
  let text = (code || '').replace(/\r\n/g, '\n').replace(/\r/g, '\n').trim();
  if (filePath.toLowerCase().endsWith('.py')) {
    text = text.replace(/Flask\(name\)/g, 'Flask(__name__)');
    text = text.replace(/if\s+name\s*==\s*["']main["']\s*:/g, 'if __name__ == "__main__":');
    text = text.replace(/if\s+name\s*==\s*__main__\s*:/g, 'if __name__ == "__main__":');
  }
  return text;
}

function languageToExtensionLocally(language) {
  const key = (language || '').trim().toLowerCase();
  const map = {
    abap: '.abap',
    bash: '.sh',
    bat: '.bat',
    batch: '.bat',
    c: '.c',
    'c#': '.cs',
    'c++': '.cpp',
    clojure: '.clj',
    cmd: '.cmd',
    coffee: '.coffee',
    coffeescript: '.coffee',
    cpp: '.cpp',
    cs: '.cs',
    csharp: '.cs',
    css: '.css',
    dart: '.dart',
    dockerfile: '.dockerfile',
    elixir: '.ex',
    erl: '.erl',
    erlang: '.erl',
    go: '.go',
    graphql: '.graphql',
    groovy: '.groovy',
    hcl: '.tf',
    html: '.html',
    ini: '.ini',
    java: '.java',
    javascript: '.js',
    js: '.js',
    json: '.json',
    jsx: '.jsx',
    kotlin: '.kt',
    kt: '.kt',
    less: '.less',
    lua: '.lua',
    markdown: '.md',
    md: '.md',
    'objective-c': '.m',
    perl: '.pl',
    php: '.php',
    powershell: '.ps1',
    ps1: '.ps1',
    py: '.py',
    python: '.py',
    r: '.r',
    rb: '.rb',
    ruby: '.rb',
    rust: '.rs',
    sass: '.sass',
    scala: '.scala',
    scss: '.scss',
    sh: '.sh',
    shell: '.sh',
    sql: '.sql',
    swift: '.swift',
    terraform: '.tf',
    toml: '.toml',
    ts: '.ts',
    tsx: '.tsx',
    typescript: '.ts',
    vue: '.vue',
    xml: '.xml',
    yaml: '.yaml',
    yml: '.yml'
  };
  return map[key] || '.txt';
}

function encodeWorkspacePath(relPath) {
  return relPath.split('/').map(segment => encodeURIComponent(segment)).join('/');
}

function runActiveHtmlFile() {
  if (!activeTabPath || !activeTabPath.toLowerCase().endsWith('.html')) return;
  const url = `/api/files/preview/${encodeWorkspacePath(activeTabPath)}`;
  window.open(url, '_blank', 'noopener');
}

function showCreationPreview(blocks) {
  const container = document.getElementById('patchPreviewContainer');
  if (!container) return;
  container.style.display = 'block';

  const title = document.getElementById('patchFileTitle');
  const body = document.getElementById('patchDiffBody');
  const tabs = document.getElementById('creationPreviewTabs');

  window._creationBlocks = Array.isArray(blocks) ? blocks : [];
  window._activeCreationPreviewIndex = 0;
  body.innerHTML = '';

  if (!window._creationBlocks.length) {
    title.textContent = 'Generated File Preview';
    if (tabs) {
      tabs.innerHTML = '';
      tabs.style.display = 'none';
    }
    body.innerHTML = '<div class="chat-error">No generated files were parsed from the AI response.</div>';
    return;
  }

  if (window._creationBlocks.length === 1) {
    title.textContent = 'New File: ' + window._creationBlocks[0].file_path;
  } else {
    title.textContent = window._creationBlocks.length + ' New Files';
  }

  if (tabs) {
    tabs.style.display = window._creationBlocks.length > 1 ? 'flex' : 'none';
    tabs.innerHTML = window._creationBlocks.map((block, index) => `
      <button type="button" class="creation-preview-tab${index === 0 ? ' active' : ''}" onclick="selectCreationPreview(${index})">
        ${escapeHtml(block.file_path)}
      </button>
    `).join('');
  }

  const headerDiv = container.querySelector('.diff-preview-header div');
  if (headerDiv) {
    headerDiv.innerHTML = `
      <button class="btn btn-primary btn-xs" id="createFilesBtn" onclick="createFilesFromBlocks()"><i class="fa-solid fa-file-circle-plus"></i> Create File${window._creationBlocks.length > 1 ? 's' : ''}</button>
      <button class="btn btn-xs" onclick="rejectProposedPatches()">Discard</button>
    `;
  }

  renderCreationPreviewBlock(0);
}

function selectCreationPreview(index) {
  renderCreationPreviewBlock(index);
}

function renderCreationPreviewBlock(index) {
  const blocks = window._creationBlocks || [];
  const block = blocks[index];
  const body = document.getElementById('patchDiffBody');
  const tabs = document.getElementById('creationPreviewTabs');
  if (!block || !body) return;

  window._activeCreationPreviewIndex = index;

  if (tabs) {
    tabs.querySelectorAll('.creation-preview-tab').forEach((tab, tabIndex) => {
      tab.classList.toggle('active', tabIndex === index);
    });
  }

  const lang = (block.language || block.file_path.split('.').pop() || 'text').toLowerCase();
  const previewCode = sanitizeCodeForEditor(block.code);
  const lineCount = previewCode ? previewCode.split('\n').length : 0;
  const cleanedArtifact = previewCode.trim() !== (block.code || '').trim();
  body.innerHTML = `
    <div class="generated-file-preview">
      <div class="generated-file-preview-header">
        <span class="generated-file-name"><i class="fa-solid fa-file-code"></i> ${escapeHtml(block.file_path)}</span>
        <div class="generated-file-preview-actions">
          <span class="generated-file-meta">${lineCount} lines${cleanedArtifact ? ' · cleaned' : ''}</span>
          <span class="code-lang-badge">${escapeHtml(lang)}</span>
          <button class="btn btn-xs" type="button" onclick="copyCreationPreviewCode(${index})"><i class="fa-solid fa-copy"></i> Copy</button>
        </div>
      </div>
      <pre class="generated-file-code">${escapeHtml(previewCode)}</pre>
    </div>
  `;
}

async function createFilesFromBlocks() {
  const blocks = window._creationBlocks;
  if (!blocks || blocks.length === 0) return;

  // Reject obvious placeholders
  const placeholders = ["code", "code here", "your code", "content", "placeholder", "todo"];
  for (let block of blocks) {
    const clean = sanitizeCodeForEditor(block.code).trim().toLowerCase();
    if (clean.length < 15 && placeholders.includes(clean)) {
      const thread = document.getElementById('chatThread');
      thread.innerHTML += `
        <div class="system-message error-message">
          <i class="fa-solid fa-circle-xmark"></i>
          <strong>Invalid code detected!</strong> The AI returned a placeholder ("${escapeHtml(block.code)}") instead of real code.
        </div>`;
      document.getElementById('patchPreviewContainer').style.display = 'none';
      return;
    }
  }

  const btn = document.getElementById('createFilesBtn');
  if (btn) { btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Creating...'; btn.disabled = true; }

  const files = blocks.map(b => ({ file_path: b.file_path, code: b.code }));

  try {
    const res = await safeFetch('/api/ai/create_files', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ files: files })
    });
    const data = await res.json();

    if (data.success) {
      logToConsole('Created ' + data.results.length + ' file(s)', "success");

      const thread = document.getElementById('chatThread');
      const fileList = data.results.map(r =>
        `<span style="cursor:pointer;text-decoration:underline;color:var(--accent);" onclick="openFile('${r.file_path}')">${escapeHtml(r.file_path)}</span>`
      ).join(', ');

      thread.innerHTML += `
        <div class="system-message success-message">
          <i class="fa-solid fa-circle-check"></i> Created: ${fileList}
        </div>`;

      document.getElementById('patchPreviewContainer').style.display = 'none';
      const creationTabs = document.getElementById('creationPreviewTabs');
      if (creationTabs) {
        creationTabs.innerHTML = '';
        creationTabs.style.display = 'none';
      }
      window._creationBlocks = [];
      window._activeCreationPreviewIndex = 0;
      await refreshFileTree();
      await refreshCheckpoints();

      if (data.results.length > 0) {
        openFile(data.results[0].file_path);
      }
    } else {
      const thread = document.getElementById('chatThread');
      thread.innerHTML += `
        <div class="system-message error-message">
          <i class="fa-solid fa-circle-xmark"></i>
          Failed to create files: ${escapeHtml(data.error || 'Unknown error')}
        </div>`;
      logToConsole("Create files error: " + data.error, "error");
    }
  } catch(e) {
    const thread = document.getElementById('chatThread');
    thread.innerHTML += `
      <div class="system-message error-message">
        <i class="fa-solid fa-circle-xmark"></i>
        Network error: ${escapeHtml(e.message)}
      </div>`;
    logToConsole("Network error: " + e.message, "error");
  }

  if (btn) { btn.innerHTML = '<i class="fa-solid fa-file-circle-plus"></i> Create Files'; btn.disabled = false; }
}

// ==================== PATCH OPERATIONS ====================
async function previewProposedPatches(patchesText) {
  const res = await safeFetch('/api/ai/preview_patch', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ patches_text: patchesText, active_file: activeTabPath || '' }) });
  const previews = await res.json();
  if (previews && previews.length > 0) {
    const container = document.getElementById('patchPreviewContainer');
    container.style.display = 'block';
    const creationTabs = document.getElementById('creationPreviewTabs');
    if (creationTabs) {
      creationTabs.innerHTML = '';
      creationTabs.style.display = 'none';
    }
    window._creationBlocks = [];
    window._activeCreationPreviewIndex = 0;
    const diffBody = document.getElementById('patchDiffBody');
    diffBody.innerHTML = '';
    previews.forEach(p => {
      document.getElementById('patchFileTitle').textContent = 'Proposed Edit: ' + p.file_path;
      diffBody.innerHTML += `<div style="color:#4f73f6;font-weight:bold;margin-bottom:4px;">${escapeHtml(p.file_path)}</div><pre class="diff-removed" style="margin:0 0 8px 0;padding:4px 8px;">- ${escapeHtml(p.search)}</pre><pre class="diff-added" style="margin:0;padding:4px 8px;">+ ${escapeHtml(p.replace)}</pre>`;
    });
    const headerDiv = container.querySelector('.diff-preview-header div');
    headerDiv.innerHTML = `
      <button class="btn btn-primary btn-xs" onclick="applyProposedPatches()">Accept</button>
      <button class="btn btn-xs" onclick="rejectProposedPatches()">Discard</button>
    `;
  }
}

async function applyProposedPatches() {
  const btn = document.querySelector('#patchPreviewContainer .btn-primary');
  if (btn) { btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i>'; btn.disabled = true; }
  const res = await safeFetch('/api/ai/apply_patch', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ patches_text: latestPatchesText, active_file: activeTabPath || '' }) });
  const data = await res.json();
  if (data.success) {
    logToConsole("Patches applied!", "success");
    document.getElementById('chatThread').innerHTML += '<div class="system-message success-message"><i class="fa-solid fa-circle-check"></i> Patches applied! <button class="btn btn-xs" onclick="undoLastCheckpoint()"><i class="fa-solid fa-undo"></i> Undo</button></div>';
    document.getElementById('patchPreviewContainer').style.display = 'none';
    refreshFileTree(); refreshCheckpoints();
    if (activeTabPath) { closeTab(activeTabPath); openFile(activeTabPath); }
  } else {
    document.getElementById('chatThread').innerHTML += `<div class="system-message error-message"><i class="fa-solid fa-circle-xmark"></i> ${escapeHtml(data.error)}</div>`;
    document.getElementById('patchPreviewContainer').style.display = 'none';
  }
  if (btn) { btn.innerHTML = 'Accept'; btn.disabled = false; }
}

function rejectProposedPatches() {
  document.getElementById('patchPreviewContainer').style.display = 'none';
  const creationTabs = document.getElementById('creationPreviewTabs');
  if (creationTabs) {
    creationTabs.innerHTML = '';
    creationTabs.style.display = 'none';
  }
  window._creationBlocks = [];
  window._activeCreationPreviewIndex = 0;
  logToConsole("Changes discarded.", "warning");
}

// ==================== CHECKPOINTS ====================
async function refreshCheckpoints() {
  try {
    const res = await safeFetch('/api/checkpoints/list');
    const data = await res.json();
    const latest = data.checkpoints ? data.checkpoints[data.checkpoints.length - 1] : null;
    document.getElementById('latestCheckpointLabel').textContent = latest ? `Latest: ${latest.description} (${latest.rel_path})` : 'No edits recorded yet.';
  } catch (err) {
    document.getElementById('latestCheckpointLabel').textContent = 'Backend offline.';
    logToConsole("Checkpoint load failed: " + err.message, "warning");
  }
}

async function undoLastCheckpoint() {
  const res = await safeFetch('/api/checkpoints/undo', { method: 'POST' });
  const data = await res.json();
  alert(data.message);
  refreshFileTree(); refreshCheckpoints();
  if (activeTabPath) { closeTab(activeTabPath); openFile(activeTabPath); }
}

// ==================== SETTINGS & MODES ====================
function openSettings() { document.getElementById('settingsOverlay').classList.add('active'); }
function closeSettings() { document.getElementById('settingsOverlay').classList.remove('active'); }

function toggleProviderSettings() {
  const prov = document.getElementById('settingProvider').value;
  document.getElementById('seleniumCredentials').style.display = prov === 'selenium' ? 'block' : 'none';
  document.getElementById('directApiCredentials').style.display = prov === 'direct_api' ? 'block' : 'none';
  document.getElementById('seleniumModes').style.display = prov === 'selenium' ? 'block' : 'none';
}

async function saveModes() {
  const deepthink = document.getElementById('modeDeepthink').checked;
  const search = document.getElementById('modeSearch').checked;
  const expert = document.getElementById('modeExpert').checked;
  const vision = document.getElementById('modeVision').checked;
  if (deepthink) { document.getElementById('modeSearch').checked = false; document.getElementById('modeSearch').disabled = true; }
  else { document.getElementById('modeSearch').disabled = false; }
  await safeFetch('/api/ai/modes', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ deepthink, search: deepthink ? false : search, expert, vision }) });
  logToConsole("Modes updated", "success");
}

async function loadAIConfig() {
  try {
    const res = await safeFetch('/api/ai/config');
    const cfg = await res.json();
    document.getElementById('settingProvider').value = cfg.provider || 'mock';
    document.getElementById('settingEmail').value = cfg.email || '';
    document.getElementById('settingPassword').value = cfg.password || '';
    document.getElementById('settingApiEndpoint').value = cfg.api_endpoint || '';
    document.getElementById('settingApiKey').value = cfg.api_key || '';
    document.getElementById('settingApiModel').value = cfg.api_model || '';
    document.getElementById('activeModelLabel').textContent = (cfg.provider || 'mock').toUpperCase();
    document.getElementById('modeDeepthink').checked = cfg.deepthink || false;
    document.getElementById('modeSearch').checked = cfg.search || false;
    document.getElementById('modeExpert').checked = cfg.expert !== undefined ? cfg.expert : true;
    document.getElementById('modeVision').checked = cfg.vision || false;
    if (cfg.deepthink) document.getElementById('modeSearch').disabled = true;
    toggleProviderSettings();
  } catch (err) {
    document.getElementById('activeModelLabel').textContent = 'OFFLINE';
    logToConsole("Config load failed: " + err.message, "warning");
    toggleProviderSettings();
  }
}

async function saveSettings() {
  const cfg = {
    provider: document.getElementById('settingProvider').value,
    email: document.getElementById('settingEmail').value,
    password: document.getElementById('settingPassword').value,
    api_endpoint: document.getElementById('settingApiEndpoint').value,
    api_key: document.getElementById('settingApiKey').value,
    api_model: document.getElementById('settingApiModel').value
  };
  await safeFetch('/api/ai/config', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(cfg) });
  closeSettings();
  document.getElementById('activeModelLabel').textContent = cfg.provider.toUpperCase();
  logToConsole("Settings saved", "success");
}

// ==================== COMMAND PALETTE ====================
let cpIdx = 0;
let cpItems = [];

function setupKeyboardShortcuts() {
  window.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === 'p') { e.preventDefault(); triggerCommandPalette(); }
    if ((e.ctrlKey || e.metaKey) && e.key === 's') { e.preventDefault(); if (activeTabPath) { const t = openTabs.find(t => t.path === activeTabPath); if (t) saveFile(activeTabPath, activeEditor.getValue()); } }
  });
}

function triggerCommandPalette() {
  const overlay = document.getElementById('commandPaletteOverlay');
  overlay.classList.toggle('active');
  if (overlay.classList.contains('active')) { document.getElementById('cmdPaletteInput').value = ''; document.getElementById('cmdPaletteInput').focus(); renderCPResults([]); }
}

function handleCmdPaletteSearch() {
  const q = document.getElementById('cmdPaletteInput').value.trim().toLowerCase();
  const actions = [
    { title: "Split Editor", type: "action", action: splitPaneEditor },
    { title: "Undo Last Edit", type: "action", action: undoLastCheckpoint },
    { title: "New AI Chat", type: "action", action: startNewChat },
    { title: "Refresh Explorer", type: "action", action: refreshFileTree },
    { title: "Open Settings", type: "action", action: openSettings }
  ];
  const files = fileIndex.map(p => ({ title: `Open: ${p}`, type: "file", path: p }));
  const merged = [...actions, ...files];
  renderCPResults(q ? merged.filter(i => i.title.toLowerCase().includes(q)) : merged.slice(0, 10));
}

function renderCPResults(items) {
  cpItems = items; cpIdx = 0;
  const list = document.getElementById('cmdPaletteList');
  list.innerHTML = '';
  items.forEach((item, idx) => {
    const div = document.createElement('div');
    div.className = 'modal-item';
    if (idx === 0) div.classList.add('selected');
    div.innerHTML = `<span>${escapeHtml(item.title)}</span><span style="font-size:10px;color:var(--text-muted);">${item.type.toUpperCase()}</span>`;
    div.onclick = () => runCPItem(item);
    list.appendChild(div);
  });
}

function handleCmdPaletteKeyDown(e) {
  const items = document.querySelectorAll('#cmdPaletteList .modal-item');
  if (!items.length) return;
  if (e.key === 'ArrowDown') { e.preventDefault(); items[cpIdx].classList.remove('selected'); cpIdx = (cpIdx + 1) % items.length; items[cpIdx].classList.add('selected'); items[cpIdx].scrollIntoView({ block: 'nearest' }); }
  else if (e.key === 'ArrowUp') { e.preventDefault(); items[cpIdx].classList.remove('selected'); cpIdx = (cpIdx - 1 + items.length) % items.length; items[cpIdx].classList.add('selected'); items[cpIdx].scrollIntoView({ block: 'nearest' }); }
  else if (e.key === 'Enter') { e.preventDefault(); if (cpItems[cpIdx]) runCPItem(cpItems[cpIdx]); }
  else if (e.key === 'Escape') { triggerCommandPalette(); }
}

function runCPItem(item) { triggerCommandPalette(); if (item.type === 'action') item.action(); else if (item.type === 'file') openFile(item.path); }

function splitPaneEditor() {
  const split = document.getElementById('monacoEditorPaneSplit');
  if (!isSplitActive) { split.style.display = 'block'; activeSplitEditor = monaco.editor.create(split, { value: activeEditor.getValue(), language: 'python', theme: 'vs-dark', automaticLayout: true, fontSize: 13, minimap: { enabled: false } }); isSplitActive = true; }
  else { split.style.display = 'none'; if (activeSplitEditor) { activeSplitEditor.dispose(); activeSplitEditor = null; } isSplitActive = false; }
}

// ==================== UTILITIES ====================
function switchBottomTab(tabId) {
  document.querySelectorAll('.bottom-tab').forEach(el => el.classList.remove('active'));
  document.querySelectorAll('.bottom-tab').forEach(el => { if (el.textContent.toLowerCase().includes(tabId)) el.classList.add('active'); });
  document.querySelectorAll('.bottom-tab-content').forEach(el => el.style.display = 'none');
  const target = document.getElementById(`tabContent-${tabId}`);
  if (target) target.style.display = tabId === 'terminal' ? 'flex' : 'block';
}

function logToConsole(msg, type = "info") {
  const out = document.getElementById('tabContent-output');
  const d = new Date().toLocaleTimeString();
  const colors = { info: "var(--text-secondary)", success: "var(--success)", error: "var(--danger)", warning: "var(--warning)" };
  out.innerHTML += `<div style="color:${colors[type] || colors.info}">[${d}] ${escapeHtml(msg)}</div>`;
  out.scrollTop = out.scrollHeight;
}

function escapeHtml(text) {
  if (!text) return "";
  return text.toString().replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#039;");
}

function getCurrentTime() { return new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }); }

function filterFileTree() {
  const query = document.getElementById('fileSearch').value.toLowerCase();
  document.querySelectorAll('.tree-node').forEach(el => {
    el.style.display = !query || el.textContent.toLowerCase().includes(query) ? 'flex' : 'none';
  });
}
