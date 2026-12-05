/**
 * YonderX Frontend — Vanilla JS SPA
 * All pages are rendered into #page-content by the router.
 */

const API = '/api';
let _accessToken = localStorage.getItem('yx_token') || null;
let _currentUser = null;
let _socket = null;

// ── API client ────────────────────────────────────────────────────────────────

async function api(method, path, body = null, opts = {}) {
  const headers = { 'Content-Type': 'application/json' };
  if (_accessToken) headers['Authorization'] = `Bearer ${_accessToken}`;
  const res = await fetch(API + path, {
    method,
    headers,
    body: body ? JSON.stringify(body) : null,
    ...opts,
  });
  if (res.status === 401 && path !== '/auth/login') {
    // Try refresh
    const refreshed = await tryRefresh();
    if (!refreshed) { logout(); return null; }
    headers['Authorization'] = `Bearer ${_accessToken}`;
    return fetch(API + path, { method, headers, body: body ? JSON.stringify(body) : null });
  }
  return res;
}

async function tryRefresh() {
  const rt = localStorage.getItem('yx_refresh');
  if (!rt) return false;
  const res = await fetch(API + '/auth/refresh', {
    method: 'POST',
    headers: { 'Authorization': `Bearer ${rt}` },
  });
  if (res.ok) {
    const data = await res.json();
    _accessToken = data.access_token;
    localStorage.setItem('yx_token', _accessToken);
    return true;
  }
  return false;
}

async function apiJSON(method, path, body = null) {
  const res = await api(method, path, body);
  if (!res) return null;
  try { return await res.json(); }
  catch { return null; }
}

// ── Toast ─────────────────────────────────────────────────────────────────────

function toast(msg, type = 'info', duration = 3500) {
  let container = document.querySelector('.toast-container');
  if (!container) {
    container = document.createElement('div');
    container.className = 'toast-container';
    document.body.appendChild(container);
  }
  const el = document.createElement('div');
  el.className = `toast ${type}`;
  el.textContent = msg;
  container.appendChild(el);
  setTimeout(() => { el.remove(); if (!container.children.length) container.remove(); }, duration);
}

// ── Auth ──────────────────────────────────────────────────────────────────────

function logout() {
  _accessToken = null;
  _currentUser = null;
  localStorage.removeItem('yx_token');
  localStorage.removeItem('yx_refresh');
  if (_socket) { _socket.disconnect(); _socket = null; }
  navigate('login');
}

async function loadCurrentUser() {
  const data = await apiJSON('GET', '/auth/me');
  if (data && data.user) { _currentUser = data.user; return data; }
  return null;
}

// ── Router ────────────────────────────────────────────────────────────────────

const routes = {
  login: renderLogin,
  register: renderRegister,
  dashboard: renderDashboard,
  'new-task': renderNewTask,
  tasks: renderTasks,
  'task-detail': renderTaskDetail,
  devices: renderDevices,
  projects: renderProjects,
  agents: renderAgents,
  history: renderHistory,
  settings: renderSettings,
};

let _currentRoute = null;
let _routeParams = {};

function navigate(route, params = {}) {
  _currentRoute = route;
  _routeParams = params;
  const targetHash = '#/' + route + (params.id ? '/' + params.id : '');
  if (window.location.hash === targetHash) {
    render();
  } else {
    window.location.hash = targetHash;
  }
}

function render() {
  const hash = window.location.hash.replace(/^#\/?/, '') || 'dashboard';
  const parts = hash.split('/');
  const route = parts[0];
  const id = parts[1];
  _currentRoute = route;
  if (id) _routeParams = { id };

  const isAuth = route === 'login' || route === 'register';
  if (!_accessToken && !isAuth) { navigate('login'); return; }
  if (_accessToken && isAuth) { navigate('dashboard'); return; }

  if (isAuth) {
    document.getElementById('app').innerHTML = '';
    (routes[route] || renderDashboard)();
    return;
  }

  renderShell();
  updateActiveNav(route);
  const content = document.getElementById('page-content');
  if (content && routes[route]) {
    content.innerHTML = '<div class="empty-state text-muted">Loading...</div>';
    routes[route](id);
  }
}

window.addEventListener('hashchange', render);

// ── Shell layout ──────────────────────────────────────────────────────────────

function renderShell() {
  if (document.getElementById('page-content')) return; // already rendered
  const user = _currentUser;

  document.getElementById('app').innerHTML = `
    <nav class="sidebar" id="sidebar">
      <div class="sidebar-logo">
        <span class="logo-name">YonderX</span>
        <span class="logo-tag">ideas go further</span>
      </div>
      <div class="sidebar-nav">
        <div class="nav-section-label">Workspace</div>
        ${navItem('dashboard','Dashboard',iconGrid())}
        ${navItem('new-task','New Task',iconPlus())}
        ${navItem('tasks','Task Inbox',iconInbox())}
        ${navItem('history','Execution History',iconClock())}
        <div class="nav-section-label">Setup</div>
        ${navItem('devices','Devices',iconMonitor())}
        ${navItem('projects','Projects',iconFolder())}
        ${navItem('agents','Agents',iconCpu())}
      </div>
      <div class="sidebar-footer">
        <span class="user-name">${user ? user.username : ''}</span>
        <button class="btn-icon" onclick="navigate('settings')" title="Settings">${iconSettings()}</button>
        <button class="btn-icon" onclick="logout()" title="Sign out">${iconLogout()}</button>
      </div>
    </nav>
    <div class="main-content">
      <header class="topbar">
        <span class="page-title" id="page-title">Dashboard</span>
        <div class="topbar-actions">
          <button class="btn btn-ghost btn-sm notif-btn" id="notif-btn" onclick="toggleNotifications()">
            ${iconBell()}
            <span class="notif-dot" id="notif-dot" style="display:none"></span>
          </button>
        </div>
      </header>
      <div class="page-body" id="page-content"></div>
    </div>
  `;
  loadNotifDot();
}

function navItem(route, label, icon) {
  return `<div class="nav-link" data-route="${route}" onclick="navigate('${route}')">${icon}<span>${label}</span></div>`;
}

function updateActiveNav(route) {
  document.querySelectorAll('.nav-link').forEach(el => {
    el.classList.toggle('active', el.dataset.route === route);
  });
  const titles = {
    dashboard: 'Dashboard', 'new-task': 'New Task', tasks: 'Task Inbox',
    history: 'Execution History', devices: 'Devices', projects: 'Projects',
    agents: 'Agents', settings: 'Settings', 'task-detail': 'Task Details',
  };
  const pt = document.getElementById('page-title');
  if (pt) pt.textContent = titles[route] || route;
}

// ── Notifications ─────────────────────────────────────────────────────────────

async function loadNotifDot() {
  const data = await apiJSON('GET', '/notifications/?unread=true');
  const dot = document.getElementById('notif-dot');
  if (dot && data && data.length > 0) dot.style.display = '';
  else if (dot) dot.style.display = 'none';
}

async function toggleNotifications() {
  let panel = document.getElementById('notif-panel');
  if (panel) { panel.remove(); return; }
  const data = await apiJSON('GET', '/notifications/') || [];
  panel = document.createElement('div');
  panel.id = 'notif-panel';
  panel.style.cssText = `
    position:fixed;top:50px;right:20px;width:320px;max-height:400px;overflow-y:auto;
    background:var(--surface);border:1px solid var(--border);border-radius:var(--radius-lg);
    z-index:999;box-shadow:0 8px 24px rgba(0,0,0,0.4);
  `;
  if (data.length === 0) {
    panel.innerHTML = '<div class="empty-state text-muted" style="padding:24px">No notifications</div>';
  } else {
    panel.innerHTML = `
      <div style="padding:12px 16px;border-bottom:1px solid var(--border);display:flex;justify-content:space-between;align-items:center">
        <strong style="font-size:13px">Notifications</strong>
        <button class="btn btn-ghost btn-sm" onclick="markAllRead()">Mark all read</button>
      </div>
      ${data.map(n => `
        <div style="padding:12px 16px;border-bottom:1px solid var(--border);${n.is_read?'':'background:var(--surface2)'}">
          <div style="font-size:13px;font-weight:${n.is_read?400:600}">${n.title}</div>
          <div class="text-muted text-sm mt-1">${timeAgo(n.created_at)}</div>
        </div>
      `).join('')}
    `;
  }
  document.body.appendChild(panel);
  setTimeout(() => document.addEventListener('click', (e) => {
    if (!panel.contains(e.target) && !e.target.closest('#notif-btn')) panel.remove();
  }, { once: true }), 10);
  await apiJSON('POST', '/notifications/read-all');
  document.getElementById('notif-dot').style.display = 'none';
}

async function markAllRead() {
  await apiJSON('POST', '/notifications/read-all');
  document.getElementById('notif-panel')?.remove();
}

// ── Dashboard ─────────────────────────────────────────────────────────────────

async function renderDashboard() {
  const [tasks, devices] = await Promise.all([
    apiJSON('GET', '/tasks/?'),
    apiJSON('GET', '/devices/'),
  ]);

  const tList = tasks || [];
  const dList = devices || [];
  const online = dList.filter(d => d.status === 'online').length;
  const running = tList.filter(t => t.status === 'RUNNING').length;
  const recent = tList.slice(0, 5);

  document.getElementById('page-content').innerHTML = `
    <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:12px;margin-bottom:24px">
      ${statCard('Total Tasks', tList.length)}
      ${statCard('Running', running)}
      ${statCard('Devices Online', `${online}/${dList.length}`)}
      ${statCard('Completed', tList.filter(t=>t.status==='COMPLETED').length)}
    </div>

    <div class="flex-between mb-2">
      <span style="font-size:13px;font-weight:600">Recent Tasks</span>
      <button class="btn btn-ghost btn-sm" onclick="navigate('new-task')">+ New Task</button>
    </div>
    ${recent.length === 0
      ? `<div class="empty-state"><h3>No tasks yet</h3><p>Submit your first task to get started.</p><br><button class="btn btn-primary" onclick="navigate('new-task')">New Task</button></div>`
      : `<div class="card" style="padding:0"><table class="table">
          <thead><tr><th>Title</th><th>Status</th><th>Mode</th><th>Created</th></tr></thead>
          <tbody>${recent.map(t => `
            <tr onclick="navigate('task-detail',{id:'${t.id}'})" style="cursor:pointer">
              <td>${esc(t.title)}</td>
              <td>${statusBadge(t.status)}</td>
              <td>${esc(t.execution_mode)}</td>
              <td class="text-muted text-sm">${timeAgo(t.created_at)}</td>
            </tr>`).join('')}
          </tbody></table></div>`}

    <div class="divider"></div>
    <div class="flex-between mb-2">
      <span style="font-size:13px;font-weight:600">Devices</span>
      <button class="btn btn-ghost btn-sm" onclick="navigate('devices')">Manage</button>
    </div>
    ${dList.length === 0
      ? `<p class="text-muted text-sm">No devices paired yet. <a href="#/devices" onclick="event.preventDefault();navigate('devices')">Pair a device</a></p>`
      : `<div class="device-grid">${dList.map(d => deviceTileSmall(d)).join('')}</div>`}
  `;
}

function statCard(label, value) {
  return `<div class="card"><div class="text-muted text-sm">${label}</div><div style="font-size:22px;font-weight:700;margin-top:4px">${value}</div></div>`;
}

function deviceTileSmall(d) {
  return `<div class="device-tile ${d.status}" onclick="navigate('devices')">
    <div class="device-name">${esc(d.device_name)}</div>
    <div class="device-meta">${esc(d.operating_system||'')}</div>
    <div class="device-status ${d.status}">${d.status.toUpperCase()}</div>
  </div>`;
}

// ── New Task form ─────────────────────────────────────────────────────────────

async function renderNewTask() {
  const devices = await apiJSON('GET', '/devices/') || [];
  const settings = await apiJSON('GET', '/notifications/settings') || {};

  document.getElementById('page-content').innerHTML = `
    <div style="max-width:640px">
      <form id="task-form" onsubmit="submitTask(event)">

        <div class="form-group">
          <label class="form-label">Device *</label>
          <select class="form-select" id="tf-device" onchange="onDeviceChange()" required>
            <option value="">Select a device...</option>
            ${devices.map(d => `<option value="${d.id}" data-status="${d.status}">${esc(d.device_name)} — ${d.status.toUpperCase()}</option>`).join('')}
          </select>
          <div id="device-status-hint" class="text-muted text-sm mt-1"></div>
        </div>

        <div class="form-group">
          <label class="form-label">Project *</label>
          <select class="form-select" id="tf-project" onchange="onProjectChange()" required disabled>
            <option value="">Select device first...</option>
          </select>
        </div>

        <div id="new-project-form" style="display:none">
          <div class="card mb-3">
            <div style="font-size:13px;font-weight:600;margin-bottom:12px">Create New Project</div>
            <div class="form-group">
              <label class="form-label">Parent Directory</label>
              <select class="form-select" id="tf-parent" onchange="updateNewProjectPath()">
                <option value="">Loading roots...</option>
              </select>
            </div>
            <div class="form-group">
              <label class="form-label">New Directory Name</label>
              <input class="form-control" id="tf-newdir" placeholder="e.g. MyNewProject" oninput="updateNewProjectPath()">
            </div>
            <div id="new-project-path-preview" class="text-muted text-sm text-mono"></div>
          </div>
        </div>

        <div class="form-group">
          <label class="form-label">Task Title *</label>
          <input class="form-control" id="tf-title" placeholder="Short, descriptive title" required>
        </div>

        <div class="form-group">
          <label class="form-label">Task Description *</label>
          <textarea class="form-control" id="tf-desc" rows="4" placeholder="Describe what you want the agent to do..." required></textarea>
        </div>

        <div class="form-group">
          <label class="form-label">Additional Instructions</label>
          <textarea class="form-control" id="tf-extra" rows="2" placeholder="Optional constraints, style preferences, context..."></textarea>
        </div>

        <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px">
          <div class="form-group">
            <label class="form-label">Category</label>
            <input class="form-control" id="tf-category" placeholder="e.g. feature, bug, refactor">
          </div>
          <div class="form-group">
            <label class="form-label">Priority</label>
            <select class="form-select" id="tf-priority">
              <option value="low">Low</option>
              <option value="normal" selected>Normal</option>
              <option value="high">High</option>
              <option value="urgent">Urgent</option>
            </select>
          </div>
        </div>

        <div class="form-group">
          <label class="form-label">Agent *</label>
          <select class="form-select" id="tf-agent" onchange="onAgentChange()" required disabled>
            <option value="">Select device first...</option>
          </select>
        </div>

        <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px">
          <div class="form-group">
            <div class="flex-between mb-1">
              <label class="form-label" style="margin-bottom:0">Model</label>
              <button type="button" class="btn btn-ghost btn-sm" id="tf-refresh-models" style="padding:1px 6px;font-size:11px;display:none" onclick="refreshModelsFromTaskForm()">Refresh</button>
            </div>
            <select class="form-select" id="tf-model" onchange="onModelChange()" disabled>
              <option value="">Select agent first...</option>
            </select>
            <div id="tf-model-hint" class="text-sm mt-1" style="display:none"></div>
          </div>
          <div class="form-group">
            <label class="form-label">Reasoning Effort</label>
            <select class="form-select" id="tf-effort" disabled>
              <option value="">Agent default</option>
            </select>
          </div>
        </div>

        <div id="task-quota-box" style="display:none" class="card mb-3"></div>

        <div class="form-group">
          <label class="form-label">Execution Mode *</label>
          <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:8px">
            ${modeCard('plan','Plan','Analyse and plan only. No code changes.')}
            ${modeCard('approval','Approval','Execute with per-step approval.')}
            ${modeCard('execute','Execute','Autonomous execution (agent defaults).')}
          </div>
          <input type="hidden" id="tf-mode" value="${settings.default_execution_mode||'plan'}">
        </div>

        <div id="offline-queue-row" style="display:none" class="form-group">
          <label style="display:flex;align-items:center;gap:8px;cursor:pointer;font-size:13px">
            <input type="checkbox" id="tf-queue"> Queue for later when device is offline
          </label>
        </div>

        <div id="task-summary" style="display:none" class="card mb-3">
          <div style="font-size:13px;font-weight:600;margin-bottom:10px">Summary</div>
          <div id="task-summary-body" style="font-size:13px;line-height:1.9;color:var(--text2)"></div>
        </div>

        <div class="flex gap-2">
          <button type="submit" class="btn btn-primary" id="submit-btn">Submit Task</button>
          <button type="button" class="btn btn-ghost" onclick="navigate('dashboard')">Cancel</button>
        </div>
      </form>
    </div>
  `;

  // Set default mode highlight
  selectMode(settings.default_execution_mode || 'plan');
}

function modeCard(value, label, desc) {
  return `<div class="mode-card" id="mode-${value}" onclick="selectMode('${value}')"
    style="border:1px solid var(--border);border-radius:var(--radius);padding:10px;cursor:pointer;transition:border-color 0.1s">
    <div style="font-weight:600;font-size:13px">${label}</div>
    <div class="text-muted text-sm mt-1">${desc}</div>
  </div>`;
}

function selectMode(value) {
  ['plan','approval','execute'].forEach(m => {
    const el = document.getElementById('mode-'+m);
    if (!el) return;
    el.style.borderColor = m === value ? 'var(--accent)' : 'var(--border)';
    el.style.background = m === value ? 'var(--surface2)' : '';
  });
  const inp = document.getElementById('tf-mode');
  if (inp) inp.value = value;
}

let _currentDeviceQuota = null;

async function onDeviceChange() {
  const deviceId = document.getElementById('tf-device').value;
  const status = document.getElementById('tf-device').selectedOptions[0]?.dataset?.status;
  const hint = document.getElementById('device-status-hint');
  const queueRow = document.getElementById('offline-queue-row');
  _currentDeviceQuota = null;

  if (status === 'offline') {
    hint.textContent = 'This device is currently offline.';
    hint.style.color = 'var(--status-offline)';
    queueRow.style.display = '';
  } else {
    hint.textContent = '';
    queueRow.style.display = 'none';
  }

  // Reset downstream
  const projSel = document.getElementById('tf-project');
  const agentSel = document.getElementById('tf-agent');
  const modelSel = document.getElementById('tf-model');
  const effortSel = document.getElementById('tf-effort');
  const quotaBox = document.getElementById('task-quota-box');
  projSel.innerHTML = '<option value="">Loading...</option>';
  projSel.disabled = true;
  agentSel.innerHTML = '<option value="">Loading...</option>';
  agentSel.disabled = true;
  modelSel.innerHTML = '<option value="">Select agent first...</option>';
  modelSel.disabled = true;
  if (effortSel) { effortSel.innerHTML = '<option value="">Agent default</option>'; effortSel.disabled = true; }
  if (quotaBox) { quotaBox.style.display = 'none'; quotaBox.innerHTML = ''; }
  document.getElementById('submit-btn').disabled = false;

  if (!deviceId) return;

  // Load projects, agents, and quota in parallel
  const [locs, agents, quota] = await Promise.all([
    apiJSON('GET', `/projects/by-device/${deviceId}`),
    apiJSON('GET', `/agents/by-device/${deviceId}?registered_only=true`),
    apiJSON('GET', `/devices/${deviceId}/quota`),
  ]);

  _currentDeviceQuota = quota;

  projSel.innerHTML = `<option value="">Select a project...</option>
    ${(locs||[]).map(l => `<option value="${l.id}" data-path="${esc(l.absolute_path)}">${esc(l.project_name||l.absolute_path)}</option>`).join('')}
    <option value="__new__">+ Create New Project</option>`;
  projSel.disabled = false;

  const aList = agents || [];
  agentSel.innerHTML = `<option value="">Select an agent...</option>
    ${aList.map(a => `<option value="${a.id}" data-provider="${esc(a.provider)}" data-models='${JSON.stringify(a.supported_models||[])}' data-efforts='${JSON.stringify(a.supported_efforts||[])}' data-model-err="${esc(a.models_error||'')}" data-refreshed="${esc(a.models_refreshed_at||'')}">${esc(a.display_name||a.provider)}</option>`).join('')}`;
  agentSel.disabled = aList.length === 0;
  if (aList.length === 0) {
    agentSel.innerHTML = '<option value="">No agents registered on this device</option>';
  } else if (aList.length === 1) {
    agentSel.value = aList[0].id;
    onAgentChange();
  }
  const refBtn = document.getElementById('tf-refresh-models');
  if (refBtn) refBtn.style.display = (status === 'online' && aList.length > 0) ? '' : 'none';
}

async function onProjectChange() {
  const sel = document.getElementById('tf-project');
  const newProjForm = document.getElementById('new-project-form');
  if (sel.value === '__new__') {
    newProjForm.style.display = '';
    // Load workspace roots
    const deviceId = document.getElementById('tf-device').value;
    const roots = await apiJSON('GET', `/devices/${deviceId}/workspace-roots`) || [];
    const parentSel = document.getElementById('tf-parent');
    parentSel.innerHTML = roots.map(r => `<option value="${esc(r.path)}">${esc(r.display_name||r.path)}</option>`).join('');
    updateNewProjectPath();
  } else {
    newProjForm.style.display = 'none';
  }
}

function updateNewProjectPath() {
  const parent = document.getElementById('tf-parent')?.value || '';
  const name = document.getElementById('tf-newdir')?.value.trim() || '';
  const preview = document.getElementById('new-project-path-preview');
  if (parent && name) {
    const sep = parent.includes('\\') ? '\\' : '/';
    preview.textContent = `Path: ${parent}${sep}${name}`;
  } else {
    preview.textContent = '';
  }
}

function onAgentChange() {
  const agentSel = document.getElementById('tf-agent');
  const modelSel = document.getElementById('tf-model');
  const effortSel = document.getElementById('tf-effort');
  const modelHint = document.getElementById('tf-model-hint');
  const opt = agentSel.selectedOptions[0];
  if (!opt || !opt.value) {
    modelSel.disabled = true;
    if (effortSel) effortSel.disabled = true;
    if (modelHint) modelHint.style.display = 'none';
    onModelChange();
    return;
  }
  const models = JSON.parse(opt.dataset.models || '[]');
  const efforts = JSON.parse(opt.dataset.efforts || '[]');
  const modelErr = opt.dataset.modelErr || '';
  const refreshedAt = opt.dataset.refreshed || '';

  if (models.length === 0) {
    modelSel.innerHTML = `<option value="">${modelErr ? 'Model discovery failed' : 'No models discovered'}</option>`;
    modelSel.disabled = true;
    if (modelHint) {
      modelHint.style.display = '';
      modelHint.style.color = 'var(--status-offline)';
      modelHint.textContent = modelErr || 'No models returned by CLI. Check authentication/network and click Refresh.';
    }
  } else if (models.length === 1) {
    const m = models[0];
    modelSel.innerHTML = `<option value="${esc(m.id||m)}" data-name="${esc(m.name||m.id||m)}" selected>${esc(m.name||m)}</option>`;
    modelSel.disabled = false;
    if (modelHint) {
      modelHint.style.display = refreshedAt ? '' : 'none';
      modelHint.style.color = 'var(--text2)';
      modelHint.textContent = refreshedAt ? `1 model discovered (${timeAgo(refreshedAt)})` : '';
    }
  } else {
    modelSel.innerHTML = `<option value="">Default model</option>${models.map(m => `<option value="${esc(m.id||m)}" data-name="${esc(m.name||m.id||m)}">${esc(m.name||m)}</option>`).join('')}`;
    modelSel.disabled = false;
    if (modelHint) {
      modelHint.style.display = (modelErr || refreshedAt) ? '' : 'none';
      modelHint.style.color = modelErr ? 'var(--status-warning)' : 'var(--text2)';
      modelHint.textContent = modelErr ? `Using cached models (${modelErr})` : (refreshedAt ? `${models.length} models (${timeAgo(refreshedAt)})` : '');
    }
  }

  if (effortSel) {
    if (efforts.length === 0) {
      effortSel.innerHTML = '<option value="">Not supported by agent</option>';
      effortSel.disabled = true;
    } else {
      const cap = s => s === 'xhigh' ? 'XHigh' : s.charAt(0).toUpperCase() + s.slice(1);
      effortSel.innerHTML = `<option value="">Agent default</option>${efforts.map(e => `<option value="${esc(e)}">${cap(e)}</option>`).join('')}`;
      effortSel.disabled = false;
    }
  }
  onModelChange();
}

async function refreshModelsFromTaskForm() {
  const deviceId = document.getElementById('tf-device')?.value;
  if (!deviceId) return;
  const r = await apiJSON('POST', `/agents/by-device/${deviceId}/refresh`);
  if (r?.error) toast(r.error, 'error');
  else {
    toast('Refreshing models from device...', 'info');
    setTimeout(() => onDeviceChange(), 3500);
  }
}

function findQuotaGroupForModel(modelId, modelName, groups) {
  if (!groups || !groups.length) return null;
  const needle = (modelName || modelId || '').toLowerCase();
  if (!needle) return null;
  for (const g of groups) {
    const desc = (g.description || '').toLowerCase();
    const gname = (g.name || '').toLowerCase();
    if (needle.includes('gemini') && gname.includes('gemini')) return g;
    if ((needle.includes('claude') || needle.includes('gpt')) && (gname.includes('claude') || gname.includes('gpt'))) return g;
    // Direct substring match against group description
    const baseName = needle.replace(/\s*\(.*?\)\s*/g, '').trim();
    if (baseName && desc.includes(baseName)) return g;
  }
  return null;
}

function onModelChange() {
  const quotaBox = document.getElementById('task-quota-box');
  const submitBtn = document.getElementById('submit-btn');
  const agentOpt = document.getElementById('tf-agent')?.selectedOptions[0];
  const modelSel = document.getElementById('tf-model');
  if (!quotaBox) return;

  if (!agentOpt || !agentOpt.value || agentOpt.dataset.provider !== 'antigravity') {
    quotaBox.style.display = 'none';
    if (submitBtn) submitBtn.disabled = false;
    return;
  }

  const q = _currentDeviceQuota;
  if (!q || (!q.groups?.length && q.freshness !== 'live')) {
    quotaBox.style.display = '';
    quotaBox.innerHTML = `<div class="text-sm" style="color:var(--status-warning)">
      Quota status: <strong>${esc(q?.freshness || 'unavailable')}</strong>${q?.retrieval_error ? ' — ' + esc(q.retrieval_error) : ''}
    </div>`;
    if (submitBtn) submitBtn.disabled = false;
    return;
  }

  const modelOpt = modelSel?.selectedOptions[0];
  const modelId = modelSel?.value || '';
  const modelName = modelOpt?.dataset?.name || modelId;
  const group = findQuotaGroupForModel(modelId, modelName, q.groups);

  const staleBadge = q.freshness === 'stale'
    ? '<span class="badge badge-queued">STALE (Device Offline)</span>'
    : `<span class="badge badge-${q.freshness === 'live' ? 'online' : 'pending'}">${esc(q.freshness)}</span>`;

  let exhausted = false;
  let body = `<div class="flex-between mb-1"><strong style="font-size:12px">Antigravity Quota</strong>${staleBadge}</div>`;

  if (group) {
    const activeBuckets = (group.buckets || []).filter(b => !b.disabled);
    const exhaustedBucket = activeBuckets.find(b => b.remaining_fraction === 0);
    if (exhaustedBucket && !q.credits_data && q.freshness !== 'stale') {
      exhausted = true;
    }
    body += `<div class="text-sm"><strong>${esc(group.name)}</strong>: ${activeBuckets.map(b => {
      const pct = Math.round((b.remaining_fraction ?? 0) * 100);
      const color = pct === 0 ? 'var(--status-offline)' : (pct < 20 ? 'var(--status-warning)' : 'var(--status-online)');
      return `<span style="color:${color};font-weight:600">${esc(b.name)}: ${pct}%</span>` + (b.reset_time ? ` <span class="text-muted">(resets ${timeAgoFuture(b.reset_time)})</span>` : '');
    }).join(' · ')}</div>`;
    if (exhausted) {
      body += `<div class="text-sm mt-1" style="color:var(--status-offline)">Selected model pool is exhausted (0% remaining) and no AI Premium credits were found. Select another model or wait for reset.</div>`;
    }
  } else {
    body += `<div class="text-sm text-muted">Select a model to see its quota pool.</div>`;
  }

  quotaBox.style.display = '';
  quotaBox.innerHTML = body;
  if (submitBtn) submitBtn.disabled = exhausted;
}

async function submitTask(e) {
  e.preventDefault();
  const deviceId = document.getElementById('tf-device').value;
  const projectVal = document.getElementById('tf-project').value;
  const mode = document.getElementById('tf-mode').value;
  const isNewProject = projectVal === '__new__';

  let locationId = projectVal;

  if (isNewProject) {
    const parent = document.getElementById('tf-parent').value;
    const dirName = document.getElementById('tf-newdir').value.trim();
    if (!parent || !dirName) { toast('Select parent directory and enter directory name', 'error'); return; }
    const sep = parent.includes('\\') ? '\\' : '/';
    const absPath = `${parent}${sep}${dirName}`;
    // Register new project location
    const result = await apiJSON('POST', '/projects/locations', {
      device_id: deviceId,
      absolute_path: absPath,
      project_name: dirName,
    });
    if (!result || result.error) { toast(result?.error || 'Failed to create project', 'error'); return; }
    locationId = result.id;
  }

  const payload = {
    title: document.getElementById('tf-title').value.trim(),
    description: document.getElementById('tf-desc').value.trim(),
    additional_instructions: document.getElementById('tf-extra').value.trim(),
    category: document.getElementById('tf-category').value.trim(),
    priority: document.getElementById('tf-priority').value,
    selected_device_id: deviceId,
    project_location_id: locationId,
    selected_agent_id: document.getElementById('tf-agent').value,
    selected_model: document.getElementById('tf-model').value || null,
    selected_effort: document.getElementById('tf-effort')?.value || null,
    execution_mode: mode,
    queue_when_offline: document.getElementById('tf-queue')?.checked || false,
  };

  const btn = document.getElementById('submit-btn');
  btn.disabled = true;
  btn.textContent = 'Submitting...';

  const result = await apiJSON('POST', '/tasks/', payload);
  btn.disabled = false;
  btn.textContent = 'Submit Task';

  if (!result) { toast('Network error', 'error'); return; }
  if (result.error) { toast(result.error, 'error'); return; }

  toast(`Task "${result.title}" submitted`, 'success');
  navigate('task-detail', { id: result.id });
}

// ── Task Inbox ────────────────────────────────────────────────────────────────

async function renderTasks() {
  const tasks = await apiJSON('GET', '/tasks/') || [];
  const c = document.getElementById('page-content');

  if (tasks.length === 0) {
    c.innerHTML = `<div class="empty-state"><h3>No tasks</h3><p>Submit your first task.</p><br><button class="btn btn-primary" onclick="navigate('new-task')">New Task</button></div>`;
    return;
  }

  c.innerHTML = `
    <div class="flex-between mb-3">
      <div></div>
      <button class="btn btn-primary btn-sm" onclick="navigate('new-task')">+ New Task</button>
    </div>
    <div class="card" style="padding:0">
      <table class="table">
        <thead><tr><th>Title</th><th>Status</th><th>Mode</th><th>Device</th><th>Created</th><th></th></tr></thead>
        <tbody>${tasks.map(t => `
          <tr>
            <td style="max-width:200px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap"><a href="#/task-detail/${t.id}" onclick="event.preventDefault();navigate('task-detail',{id:'${t.id}'})">${esc(t.title)}</a></td>
            <td>${statusBadge(t.status)}</td>
            <td>${esc(t.execution_mode)}</td>
            <td class="text-muted text-sm">${esc(t.selected_device_id.slice(0,8)+'...')}</td>
            <td class="text-muted text-sm">${timeAgo(t.created_at)}</td>
            <td>${t.status==='PENDING'||t.status==='QUEUED'?`<button class="btn btn-ghost btn-sm" onclick="cancelTask('${t.id}')">Cancel</button>`:''}</td>
          </tr>`).join('')}
        </tbody>
      </table>
    </div>`;
}

async function cancelTask(taskId) {
  if (!confirm('Cancel this task?')) return;
  const r = await apiJSON('POST', `/tasks/${taskId}/cancel`);
  if (r?.error) toast(r.error, 'error');
  else { toast('Task cancelled', 'info'); renderTasks(); }
}

// ── Task Detail ───────────────────────────────────────────────────────────────

async function renderTaskDetail(taskId) {
  if (!taskId) taskId = _routeParams.id;
  const [task, logsData] = await Promise.all([
    apiJSON('GET', `/tasks/${taskId}`),
    apiJSON('GET', `/tasks/${taskId}/logs`),
  ]);
  if (!task || task.error) { document.getElementById('page-content').innerHTML = '<div class="empty-state">Task not found</div>'; return; }

  const logs = logsData || [];
  const latestExec = task.executions && task.executions[0];

  document.getElementById('page-content').innerHTML = `
    <div style="max-width:800px">
      <div class="flex-between mb-3">
        <div>
          <div style="font-size:18px;font-weight:700">${esc(task.title)}</div>
          <div class="text-muted text-sm mt-1">${statusBadge(task.status)} &nbsp; ${esc(task.execution_mode)} mode &nbsp; ${timeAgo(task.created_at)}</div>
        </div>
        <div class="flex gap-2">
          ${task.status==='FAILED'||task.status==='CANCELLED'?`<button class="btn btn-ghost btn-sm" onclick="retryTask('${task.id}')">Retry</button>`:''}
          ${task.status==='PENDING'||task.status==='QUEUED'?`<button class="btn btn-danger btn-sm" onclick="cancelTask2('${task.id}')">Cancel</button>`:''}
        </div>
      </div>

      <div class="card mb-3">
        <div style="font-size:13px;font-weight:600;margin-bottom:8px">Description</div>
        <div style="font-size:13px;line-height:1.6;white-space:pre-wrap">${esc(task.description)}</div>
        ${task.additional_instructions?`<div class="divider"></div><div class="text-muted text-sm"><strong>Additional instructions:</strong> ${esc(task.additional_instructions)}</div>`:''}
      </div>

      <div class="card mb-3">
        <div style="font-size:13px;font-weight:600;margin-bottom:8px">Execution Configuration</div>
        <table style="font-size:13px;border-collapse:collapse;width:100%">
          <tr><td style="color:var(--text2);padding:3px 12px 3px 0;width:140px">Device</td><td>${esc(task.selected_device_id)}</td></tr>
          <tr><td style="color:var(--text2);padding:3px 12px 3px 0">Directory</td><td class="text-mono">${esc(task.project_location?.absolute_path||'—')}</td></tr>
          <tr><td style="color:var(--text2);padding:3px 12px 3px 0">Agent</td><td>${esc(task.selected_agent?.display_name||task.selected_agent?.provider||'—')}</td></tr>
          <tr><td style="color:var(--text2);padding:3px 12px 3px 0">Model</td><td>${esc(task.selected_model||'Default')}</td></tr>
          ${(task.selected_effort||latestExec?.effort)?`<tr><td style="color:var(--text2);padding:3px 12px 3px 0">Reasoning Effort</td><td>${esc(task.selected_effort||latestExec.effort)}</td></tr>`:''}
          <tr><td style="color:var(--text2);padding:3px 12px 3px 0">Mode</td><td>${esc(task.execution_mode)}</td></tr>
          ${latestExec?`<tr><td style="color:var(--text2);padding:3px 12px 3px 0">Git branch</td><td class="text-mono">${esc(latestExec.git_branch||'—')}</td></tr>`:''}
        </table>
      </div>

      <div class="mb-2 flex-between">
        <span style="font-size:13px;font-weight:600">Execution Log</span>
        <button class="btn btn-ghost btn-sm" onclick="renderTaskDetail('${task.id}')">Refresh</button>
      </div>
      ${logs.length === 0
        ? '<div class="log-viewer text-muted">No logs yet.</div>'
        : `<div class="log-viewer">${logs.map(l => `<span class="log-line-${l.stream_type}">${esc(l.content)}</span>`).join('')}</div>`}
    </div>
  `;
}

async function retryTask(taskId) {
  const r = await apiJSON('POST', `/tasks/${taskId}/retry`);
  if (r?.error) toast(r.error, 'error');
  else { toast('Task queued for retry', 'info'); renderTaskDetail(taskId); }
}

async function cancelTask2(taskId) {
  if (!confirm('Cancel this task?')) return;
  const r = await apiJSON('POST', `/tasks/${taskId}/cancel`);
  if (r?.error) toast(r.error, 'error');
  else { toast('Cancelled', 'info'); renderTaskDetail(taskId); }
}

// ── Devices ───────────────────────────────────────────────────────────────────

async function renderDevices() {
  const devices = await apiJSON('GET', '/devices/') || [];
  const c = document.getElementById('page-content');
  c.innerHTML = `
    <div class="flex-between mb-3">
      <span class="text-muted text-sm">${devices.length} device${devices.length!==1?'s':''} registered</span>
      <button class="btn btn-primary btn-sm" onclick="startPairing()">+ Add Device</button>
    </div>
    ${devices.length === 0
      ? `<div class="empty-state"><h3>No devices paired</h3><p>Add this or another computer to get started.</p><br><button class="btn btn-primary" onclick="startPairing()">Pair a Device</button></div>`
      : `<div class="device-grid">${devices.map(d => deviceTileFull(d)).join('')}</div>`}
    <div id="pairing-modal-container"></div>
  `;
}

function deviceTileFull(d) {
  return `<div class="device-tile ${d.status}">
    <div class="flex-between">
      <div class="device-name">${esc(d.device_name)}</div>
      <span class="badge badge-${d.status}">${d.status}</span>
    </div>
    <div class="device-meta mt-1">${esc(d.operating_system||'Unknown OS')}</div>
    <div class="device-meta">Agent: ${esc(d.agent_version||'—')}</div>
    <div class="device-meta text-sm">Last seen: ${d.last_heartbeat?timeAgo(d.last_heartbeat):'never'}</div>
    <div class="flex gap-2 mt-2">
      <button class="btn btn-ghost btn-sm" onclick="showDeviceDetail('${d.id}')">Details</button>
      <button class="btn btn-ghost btn-sm" style="color:var(--status-offline)" onclick="revokeDevice('${d.id}')">Revoke</button>
    </div>
  </div>`;
}

async function startPairing() {
  const data = await apiJSON('POST', '/devices/initiate-pairing');
  if (!data || data.error) { toast(data?.error||'Failed to generate pairing code', 'error'); return; }

  document.getElementById('pairing-modal-container').innerHTML = `
    <div class="modal-overlay" id="pairing-modal">
      <div class="modal">
        <div class="modal-header">Pair New Device <button class="btn btn-ghost btn-sm" onclick="document.getElementById('pairing-modal').remove()">Close</button></div>
        <p class="text-muted text-sm mb-3">Run the Local Agent on the target computer and use the pairing code below.</p>
        <div class="card" style="text-align:center;padding:24px">
          <div style="font-size:32px;font-weight:700;letter-spacing:0.2em;font-family:var(--font-mono)">${data.pairing_code}</div>
          <div class="text-muted text-sm mt-2">Expires at ${new Date(data.expires_at).toLocaleTimeString()}</div>
        </div>
        <div class="mt-3 card" style="background:var(--bg)">
          <div class="text-muted text-sm mb-1">On the target computer, run:</div>
          <code class="text-mono" style="font-size:12px;word-break:break-all">python agent.py pair --code ${data.pairing_code} --server http://&lt;server-ip&gt;:5000</code>
        </div>
        <div class="modal-footer">
          <button class="btn" onclick="document.getElementById('pairing-modal').remove();renderDevices()">Done</button>
        </div>
      </div>
    </div>`;
}

async function showDeviceDetail(deviceId) {
  const [device, roots, agents] = await Promise.all([
    apiJSON('GET', `/devices/${deviceId}`),
    apiJSON('GET', `/devices/${deviceId}/workspace-roots`),
    apiJSON('GET', `/agents/by-device/${deviceId}`),
  ]);

  document.getElementById('pairing-modal-container').innerHTML = `
    <div class="modal-overlay" id="device-detail-modal">
      <div class="modal">
        <div class="modal-header">${esc(device.device_name)} <button class="btn btn-ghost btn-sm" onclick="document.getElementById('device-detail-modal').remove()">Close</button></div>
        <div class="mb-3">
          <div class="form-group">
            <label class="form-label">Device Name</label>
            <input class="form-control" id="dd-name" value="${esc(device.device_name)}">
          </div>
          <button class="btn btn-sm" onclick="renameDevice('${deviceId}')">Save Name</button>
        </div>
        <div class="divider"></div>
        <div style="font-size:13px;font-weight:600;margin-bottom:8px">Workspace Roots</div>
        ${(roots||[]).map(r=>`<div class="flex-between mb-1"><span class="text-mono text-sm">${esc(r.path)}</span></div>`).join('') || '<div class="text-muted text-sm">None registered</div>'}
        <div class="flex gap-2 mt-2">
          <input class="form-control" id="dd-newroot" placeholder="e.g. C:\\Projects" style="flex:1">
          <button class="btn btn-sm" onclick="addRootFromModal('${deviceId}')">Add Root</button>
        </div>
        <div class="divider"></div>
        <div style="font-size:13px;font-weight:600;margin-bottom:8px">Detected Agents</div>
        ${(agents||[]).map(a=>`
          <div class="flex-between mb-2">
            <span>${esc(a.display_name||a.provider)} <span class="text-muted text-sm">${esc(a.version||'')}</span></span>
            ${a.is_registered
              ?`<button class="btn btn-ghost btn-sm" onclick="unregisterAgent('${a.id}','${deviceId}')">Unregister</button>`
              :`<button class="btn btn-sm" onclick="registerAgent('${a.id}','${deviceId}')">Register</button>`}
          </div>`).join('') || '<div class="text-muted text-sm">No agents detected yet.</div>'}
      </div>
    </div>`;
}

async function renameDevice(deviceId) {
  const name = document.getElementById('dd-name').value.trim();
  if (!name) return;
  const r = await apiJSON('PATCH', `/devices/${deviceId}`, { device_name: name });
  if (r?.error) toast(r.error, 'error');
  else toast('Renamed', 'success');
}

async function addRootFromModal(deviceId) {
  const path = document.getElementById('dd-newroot').value.trim();
  if (!path) return;
  const r = await apiJSON('POST', `/devices/${deviceId}/workspace-roots`, { path });
  if (r?.error) toast(r.error, 'error');
  else { toast('Root added', 'success'); showDeviceDetail(deviceId); }
}

async function registerAgent(agentId, deviceId) {
  const r = await apiJSON('POST', `/agents/${agentId}/register`);
  if (r?.error) toast(r.error,'error'); else { toast('Agent registered','success'); showDeviceDetail(deviceId); }
}

async function unregisterAgent(agentId, deviceId) {
  const r = await apiJSON('POST', `/agents/${agentId}/unregister`);
  if (r?.error) toast(r.error,'error'); else { toast('Agent unregistered','info'); showDeviceDetail(deviceId); }
}

async function revokeDevice(deviceId) {
  if (!confirm('Revoke this device? It will lose access immediately.')) return;
  const r = await apiJSON('POST', `/devices/${deviceId}/revoke`);
  if (r?.error) toast(r.error,'error'); else { toast('Device revoked','success'); renderDevices(); }
}

// ── Projects ──────────────────────────────────────────────────────────────────

async function renderProjects() {
  const projects = await apiJSON('GET', '/projects/') || [];
  const c = document.getElementById('page-content');
  c.innerHTML = `
    <div class="flex-between mb-3">
      <span class="text-muted text-sm">${projects.length} project${projects.length!==1?'s':''}</span>
    </div>
    ${projects.length === 0
      ? `<div class="empty-state"><h3>No projects</h3><p>Register a project directory when submitting your first task.</p></div>`
      : `<div class="card" style="padding:0"><table class="table">
          <thead><tr><th>Project</th><th>Locations</th><th>Created</th></tr></thead>
          <tbody>${projects.map(p=>`
            <tr>
              <td><strong>${esc(p.name)}</strong>${p.description?`<div class="text-muted text-sm">${esc(p.description)}</div>`:''}</td>
              <td class="text-muted text-sm">—</td>
              <td class="text-muted text-sm">${timeAgo(p.created_at)}</td>
            </tr>`).join('')}
          </tbody></table></div>`}
  `;
}

// ── Agents ────────────────────────────────────────────────────────────────────

async function renderAgents() {
  const devices = await apiJSON('GET', '/devices/') || [];
  const c = document.getElementById('page-content');
  if (devices.length === 0) {
    c.innerHTML = `<div class="empty-state"><h3>No devices</h3><p>Pair a device first.</p></div>`;
    return;
  }
  const rows = [];
  const quotas = [];
  for (const d of devices) {
    const [agents, quota] = await Promise.all([
      apiJSON('GET', `/agents/by-device/${d.id}`),
      apiJSON('GET', `/devices/${d.id}/quota`),
    ]);
    for (const a of (agents || [])) {
      rows.push({ device: d, agent: a });
    }
    if (quota) quotas.push({ device: d, quota });
  }
  c.innerHTML = (rows.length === 0
    ? `<div class="empty-state"><h3>No agents detected</h3><p>Start the Local Agent on a paired device. It will discover installed coding agents automatically.</p></div>`
    : `<div class="card" style="padding:0"><table class="table">
        <thead><tr><th>Agent</th><th>Device</th><th>Models</th><th>Efforts</th><th>Registered</th><th></th></tr></thead>
        <tbody>${rows.map(({device:d,agent:a})=>`
          <tr>
            <td><strong>${esc(a.display_name||a.provider)}</strong> <span class="text-muted text-sm">${esc(a.version||'')}</span><div class="text-muted text-sm text-mono">${esc(a.executable_path||'')}</div></td>
            <td>${esc(d.device_name)}</td>
            <td>${(a.supported_models||[]).length} model(s)${a.models_refreshed_at?`<div class="text-muted text-sm">${timeAgo(a.models_refreshed_at)}</div>`:''}${a.models_error?`<div class="text-sm" style="color:var(--status-offline)">${esc(a.models_error)}</div>`:''}</td>
            <td class="text-sm text-muted">${(a.supported_efforts||[]).join(', ')||'—'}</td>
            <td>${a.is_registered?'<span style="color:var(--status-online)">Yes</span>':'<span style="color:var(--text2)">No</span>'}</td>
            <td class="flex gap-2">
              <button class="btn btn-ghost btn-sm" ${d.status!=='online'?'disabled title="Device offline"':''} onclick="refreshModels('${d.id}')">Refresh Models</button>
              ${a.is_registered
                ?`<button class="btn btn-ghost btn-sm" onclick="unregisterAgent('${a.id}','${d.id}')">Unregister</button>`
                :`<button class="btn btn-sm" onclick="registerAgent('${a.id}','${d.id}')">Register</button>`}
            </td>
          </tr>`).join('')}
        </tbody></table></div>`)
    + `<div class="divider"></div>
       <div style="font-size:14px;font-weight:600;margin-bottom:12px">Antigravity Quota & Usage</div>
       ${quotas.map(({device:d, quota:q}) => renderQuotaCard(d, q)).join('')}`;
}

function renderQuotaCard(device, q) {
  const isOffline = device.status !== 'online';
  const freshnessBadge = q.freshness === 'stale'
    ? '<span class="badge badge-queued">STALE — Device Offline</span>'
    : q.freshness === 'live'
      ? '<span class="badge badge-online">LIVE</span>'
      : q.freshness === 'error'
        ? '<span class="badge badge-failed">ERROR</span>'
        : `<span class="badge badge-pending">${esc(q.freshness||'unavailable')}</span>`;

  const groupsHtml = (q.groups && q.groups.length > 0)
    ? `<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:10px;margin-top:12px">
        ${q.groups.map(g => `
          <div style="border:1px solid var(--border);border-radius:var(--radius);padding:12px;background:var(--surface2)">
            <div style="font-weight:600;font-size:13px">${esc(g.name)}</div>
            <div class="text-muted text-sm mb-2">${esc(g.description||'')}</div>
            ${(g.buckets||[]).map(b => {
              if (b.disabled) {
                return `<div class="text-sm text-muted mt-1">${esc(b.name)}: <em>disabled</em></div>`;
              }
              const pct = Math.round((b.remaining_fraction ?? 0) * 100);
              const color = pct === 0 ? 'var(--status-offline)' : (pct < 20 ? 'var(--status-warning)' : 'var(--status-online)');
              return `<div class="mt-1">
                <div class="flex-between text-sm"><span>${esc(b.name)}</span><strong style="color:${color}">${pct}%</strong></div>
                <div style="height:4px;background:var(--border);border-radius:2px;margin-top:3px;overflow:hidden">
                  <div style="height:100%;width:${pct}%;background:${color}"></div>
                </div>
                ${b.reset_time ? `<div class="text-muted text-sm mt-1">Resets ${timeAgoFuture(b.reset_time)} (${new Date(b.reset_time).toLocaleString()})</div>` : ''}
              </div>`;
            }).join('')}
          </div>
        `).join('')}
      </div>`
    : `<div class="text-muted text-sm mt-2">${esc(q.retrieval_error || 'No quota pools retrieved yet.')}</div>`;

  const creditsHtml = q.credits_data
    ? `<div class="mt-2 text-sm"><strong>AI Premium Credits:</strong> ${esc(JSON.stringify(q.credits_data))}</div>`
    : (q.credits_error ? `<div class="mt-2 text-sm text-muted"><strong>AI Premium Credits:</strong> ${esc(q.credits_error)}</div>` : '');

  return `<div class="card mb-3">
    <div class="flex-between">
      <div>
        <strong>${esc(device.device_name)}</strong>
        ${q.account_identity ? `<span class="text-muted text-sm"> (${esc(q.account_identity)})</span>` : ''}
        <div class="text-muted text-sm">Last refreshed: ${q.refreshed_at ? timeAgo(q.refreshed_at) + ' (' + new Date(q.refreshed_at).toLocaleString() + ')' : 'never'}</div>
      </div>
      <div class="flex gap-2">
        ${freshnessBadge}
        <button class="btn btn-sm" ${isOffline?'disabled title="Device is offline"':''} onclick="refreshQuota('${device.id}')">Refresh</button>
      </div>
    </div>
    ${groupsHtml}
    ${creditsHtml}
  </div>`;
}

async function refreshModels(deviceId) {
  const r = await apiJSON('POST', `/agents/by-device/${deviceId}/refresh`);
  if (r?.error) toast(r.error, 'error');
  else { toast('Model refresh requested — agent will update on next heartbeat', 'info'); setTimeout(() => renderAgents(), 4000); }
}

async function refreshQuota(deviceId) {
  const r = await apiJSON('POST', `/devices/${deviceId}/quota/refresh`);
  if (r?.error) toast(r.error, 'error');
  else { toast('Quota refresh requested — agent will update on next heartbeat', 'info'); setTimeout(() => renderAgents(), 4000); }
}

// ── Execution History ─────────────────────────────────────────────────────────

async function renderHistory() {
  const tasks = await apiJSON('GET', '/tasks/') || [];
  const finished = tasks.filter(t=>['COMPLETED','FAILED','CANCELLED'].includes(t.status));
  const c = document.getElementById('page-content');
  c.innerHTML = finished.length === 0
    ? `<div class="empty-state"><h3>No finished tasks</h3></div>`
    : `<div class="card" style="padding:0"><table class="table">
        <thead><tr><th>Title</th><th>Status</th><th>Mode</th><th>Created</th></tr></thead>
        <tbody>${finished.map(t=>`
          <tr onclick="navigate('task-detail',{id:'${t.id}'})" style="cursor:pointer">
            <td>${esc(t.title)}</td>
            <td>${statusBadge(t.status)}</td>
            <td>${esc(t.execution_mode)}</td>
            <td class="text-muted text-sm">${timeAgo(t.created_at)}</td>
          </tr>`).join('')}
        </tbody></table></div>`;
}

// ── Settings ──────────────────────────────────────────────────────────────────

async function renderSettings() {
  const data = await apiJSON('GET', '/notifications/settings') || {};
  const theme = document.documentElement.dataset.theme || 'dark';
  const c = document.getElementById('page-content');
  c.innerHTML = `
    <div style="max-width:480px">
      <div class="card">
        <div style="font-size:13px;font-weight:600;margin-bottom:12px">Appearance</div>
        <div class="form-group">
          <label class="form-label">Theme</label>
          <select class="form-select" id="s-theme" onchange="applyTheme(this.value)">
            <option value="dark" ${theme==='dark'?'selected':''}>Dark (AMOLED)</option>
            <option value="light" ${theme==='light'?'selected':''}>Light</option>
          </select>
        </div>
      </div>
      <div class="card mt-3">
        <div style="font-size:13px;font-weight:600;margin-bottom:12px">Task Defaults</div>
        <div class="form-group">
          <label class="form-label">Default Execution Mode</label>
          <select class="form-select" id="s-mode">
            <option value="plan" ${data.default_execution_mode==='plan'?'selected':''}>Plan</option>
            <option value="approval" ${data.default_execution_mode==='approval'?'selected':''}>Approval</option>
            <option value="execute" ${data.default_execution_mode==='execute'?'selected':''}>Execute</option>
          </select>
        </div>
        <button class="btn btn-primary btn-sm" onclick="saveSettings()">Save</button>
      </div>
      <div class="card mt-3">
        <div style="font-size:13px;font-weight:600;margin-bottom:12px">Account</div>
        <div class="mb-2 text-muted text-sm">Signed in as <strong>${_currentUser?.username||''}</strong> (${_currentUser?.email||''})</div>
        <button class="btn btn-danger btn-sm" onclick="logout()">Sign Out</button>
      </div>
    </div>`;
}

async function saveSettings() {
  const mode = document.getElementById('s-mode').value;
  const r = await apiJSON('PATCH', '/notifications/settings', { default_execution_mode: mode });
  if (r) toast('Settings saved', 'success'); else toast('Failed to save', 'error');
}

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme === 'light' ? 'light' : '';
  localStorage.setItem('yx_theme', theme);
}

// ── Auth pages ────────────────────────────────────────────────────────────────

function renderLogin() {
  document.getElementById('app').innerHTML = `
    <div class="auth-page">
      <div class="auth-box">
        <div class="auth-logo">
          <h1>YonderX</h1>
          <p>Ideas go further.</p>
        </div>
        <form onsubmit="doLogin(event)">
          <div class="form-group">
            <label class="form-label">Username or Email</label>
            <input class="form-control" id="l-user" required autofocus>
          </div>
          <div class="form-group">
            <label class="form-label">Password</label>
            <input class="form-control" id="l-pass" type="password" required>
          </div>
          <button type="submit" class="btn btn-primary w-full">Sign In</button>
        </form>
        <div class="auth-link">No account? <a href="#/register" onclick="event.preventDefault();navigate('register')">Create one</a></div>
      </div>
    </div>`;
}

async function doLogin(e) {
  e.preventDefault();
  const username = document.getElementById('l-user').value;
  const password = document.getElementById('l-pass').value;
  const res = await fetch(API + '/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password }),
  });
  const data = await res.json();
  if (!res.ok) { toast(data.error || 'Login failed', 'error'); return; }
  _accessToken = data.access_token;
  _currentUser = data.user;
  localStorage.setItem('yx_token', data.access_token);
  localStorage.setItem('yx_refresh', data.refresh_token);
  navigate('dashboard');
}

function renderRegister() {
  document.getElementById('app').innerHTML = `
    <div class="auth-page">
      <div class="auth-box">
        <div class="auth-logo">
          <h1>YonderX</h1>
          <p>Create your account</p>
        </div>
        <form onsubmit="doRegister(event)">
          <div class="form-group">
            <label class="form-label">Username</label>
            <input class="form-control" id="r-user" required autofocus>
          </div>
          <div class="form-group">
            <label class="form-label">Email</label>
            <input class="form-control" id="r-email" type="email" required>
          </div>
          <div class="form-group">
            <label class="form-label">Password</label>
            <input class="form-control" id="r-pass" type="password" required minlength="8">
          </div>
          <button type="submit" class="btn btn-primary w-full">Create Account</button>
        </form>
        <div class="auth-link">Already have an account? <a href="#/login" onclick="event.preventDefault();navigate('login')">Sign in</a></div>
      </div>
    </div>`;
}

async function doRegister(e) {
  e.preventDefault();
  const res = await fetch(API + '/auth/register', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      username: document.getElementById('r-user').value,
      email: document.getElementById('r-email').value,
      password: document.getElementById('r-pass').value,
    }),
  });
  const data = await res.json();
  if (!res.ok) { toast(data.error || 'Registration failed', 'error'); return; }
  toast('Account created. Sign in now.', 'success');
  navigate('login');
}

// ── Utilities ─────────────────────────────────────────────────────────────────

function esc(str) {
  return String(str||'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}

function timeAgo(isoStr) {
  if (!isoStr) return '—';
  const diff = (Date.now() - new Date(isoStr).getTime()) / 1000;
  if (diff < 60) return 'just now';
  if (diff < 3600) return Math.floor(diff/60) + 'm ago';
  if (diff < 86400) return Math.floor(diff/3600) + 'h ago';
  return Math.floor(diff/86400) + 'd ago';
}

function timeAgoFuture(isoStr) {
  if (!isoStr) return '';
  const diff = (new Date(isoStr).getTime() - Date.now()) / 1000;
  if (diff <= 0) return 'now';
  if (diff < 3600) return 'in ' + Math.ceil(diff/60) + 'm';
  if (diff < 86400) return 'in ' + Math.floor(diff/3600) + 'h';
  const days = Math.floor(diff/86400);
  const hrs = Math.floor((diff % 86400) / 3600);
  return `in ${days}d ${hrs}h`;
}

function statusBadge(status) {
  const map = {
    PENDING:'pending', QUEUED:'queued', CLAIMED:'pending', RUNNING:'running',
    WAITING_FOR_APPROVAL:'queued', REVIEW:'queued', COMPLETED:'completed',
    FAILED:'failed', CANCELLED:'cancelled', PAUSED:'pending',
  };
  return `<span class="badge badge-${map[status]||'pending'}">${status}</span>`;
}

// ── SVG Icons (Lucide-compatible, inline) ─────────────────────────────────────

const svgWrap = (d) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><path d="${d}"/></svg>`;
function iconGrid() { return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><rect x="3" y="3" width="7" height="7" stroke-linecap="round" stroke-linejoin="round"/><rect x="14" y="3" width="7" height="7" stroke-linecap="round" stroke-linejoin="round"/><rect x="3" y="14" width="7" height="7" stroke-linecap="round" stroke-linejoin="round"/><rect x="14" y="14" width="7" height="7" stroke-linecap="round" stroke-linejoin="round"/></svg>`; }
function iconPlus() { return svgWrap('M12 5v14M5 12h14'); }
function iconInbox() { return svgWrap('M22 12h-6l-2 3H10l-2-3H2M5.45 5.11L2 12v6a2 2 0 002 2h16a2 2 0 002-2v-6l-3.45-6.89A2 2 0 0016.76 4H7.24a2 2 0 00-1.79 1.11z'); }
function iconClock() { return svgWrap('M12 22c5.523 0 10-4.477 10-10S17.523 2 12 2 2 6.477 2 12s4.477 10 10 10zM12 6v6l4 2'); }
function iconMonitor() { return svgWrap('M20 3H4a1 1 0 00-1 1v12a1 1 0 001 1h16a1 1 0 001-1V4a1 1 0 00-1-1zM8 21h8M12 17v4'); }
function iconFolder() { return svgWrap('M22 19a2 2 0 01-2 2H4a2 2 0 01-2-2V5a2 2 0 012-2h5l2 3h9a2 2 0 012 2z'); }
function iconCpu() { return svgWrap('M18 4H6a2 2 0 00-2 2v12a2 2 0 002 2h12a2 2 0 002-2V6a2 2 0 00-2-2zM9 9h6v6H9z'); }
function iconSettings() { return svgWrap('M12 15a3 3 0 100-6 3 3 0 000 6zM19.4 15a1.65 1.65 0 00.33 1.82l.06.06a2 2 0 010 2.83 2 2 0 01-2.83 0l-.06-.06a1.65 1.65 0 00-1.82-.33 1.65 1.65 0 00-1 1.51V21a2 2 0 01-4 0v-.09A1.65 1.65 0 009 19.4a1.65 1.65 0 00-1.82.33l-.06.06a2 2 0 01-2.83-2.83l.06-.06A1.65 1.65 0 004.68 15a1.65 1.65 0 00-1.51-1H3a2 2 0 010-4h.09A1.65 1.65 0 004.6 9a1.65 1.65 0 00-.33-1.82l-.06-.06a2 2 0 012.83-2.83l.06.06A1.65 1.65 0 009 4.68a1.65 1.65 0 001-1.51V3a2 2 0 014 0v.09a1.65 1.65 0 001 1.51 1.65 1.65 0 001.82-.33l.06-.06a2 2 0 012.83 2.83l-.06.06A1.65 1.65 0 0019.4 9a1.65 1.65 0 001.51 1H21a2 2 0 010 4h-.09a1.65 1.65 0 00-1.51 1z'); }
function iconLogout() { return svgWrap('M9 21H5a2 2 0 01-2-2V5a2 2 0 012-2h4M16 17l5-5-5-5M21 12H9'); }
function iconBell() { return svgWrap('M18 8A6 6 0 006 8c0 7-3 9-3 9h18s-3-2-3-9M13.73 21a2 2 0 01-3.46 0'); }

// ── Init ──────────────────────────────────────────────────────────────────────

async function init() {
  // Apply saved theme
  const savedTheme = localStorage.getItem('yx_theme') || 'dark';
  document.documentElement.dataset.theme = savedTheme === 'light' ? 'light' : '';

  if (_accessToken) {
    const data = await loadCurrentUser();
    if (!data) { logout(); return; }
  }
  render();
}

init();
