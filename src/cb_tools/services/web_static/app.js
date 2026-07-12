const $ = (selector) => document.querySelector(selector);
let savedSort = "status";
try { savedSort = localStorage.getItem("cb-sort") || "status"; } catch (_) {}
const state = {
  overview: null, query: "", filter: "all", sort: savedSort,
  busy: false, avatarTarget: null,
};
const nextCheckClock = new CountdownClock();

const statusPriority = {
  recording: 0, checking: 1, waiting: 2, offline: 3, error: 4, paused: 5,
};

const statusInfo = {
  recording: ["正在录制", "recording"],
  offline: ["未开播", "offline"],
  waiting: ["等待检查", "waiting"],
  checking: ["检查中", "checking"],
  paused: ["已暂停", "paused"],
  error: ["异常", "error"],
};

function escapeHtml(value = "") {
  return String(value).replace(/[&<>"']/g, c => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;"
  })[c]);
}

function formatDate(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat("zh-CN", {
    month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit",
    hour12: false
  }).format(date).replaceAll("/", "-");
}

function duration(start, end = null) {
  if (!start) return "—";
  const seconds = Math.max(0, Math.floor((new Date(end || Date.now()) - new Date(start)) / 1000));
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const mins = Math.floor((seconds % 3600) / 60);
  const secs = seconds % 60;
  if (days) return `${days}天 ${String(hours).padStart(2, "0")}:${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
  return `${String(hours).padStart(2, "0")}:${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

function formatBytes(bytes) {
  if (bytes == null) return "—";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = bytes, index = 0;
  while (value >= 1024 && index < units.length - 1) { value /= 1024; index++; }
  return `${value.toFixed(index > 2 ? 1 : 0)} ${units[index]}`;
}

function filename(path) {
  if (!path) return "尚无下载文件";
  return path.split(/[\\/]/).pop();
}

function modelRowKey(model) {
  const record = model.download || {};
  return JSON.stringify({
    name: model.name,
    status: model.status,
    avatar_url: model.avatar_url || "",
    started_at: record.started_at || "",
    ended_at: record.ended_at || "",
    output_file: record.output_file || "",
    record_status: record.status || "",
  });
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (response.status === 401) {
    window.location.replace("/login");
    throw new Error("登录已过期");
  }
  if (!response.ok) {
    let message = `请求失败（${response.status}）`;
    try {
      const body = await response.json();
      if (typeof body.detail === "string") message = body.detail;
      else if (Array.isArray(body.detail)) message = body.detail[0]?.msg || message;
    } catch (_) {}
    throw new Error(message);
  }
  return response.json();
}

function toast(message, error = false) {
  const node = document.createElement("div");
  node.className = `toast ${error ? "error" : ""}`;
  node.textContent = message;
  $("#toastStack").append(node);
  setTimeout(() => node.remove(), 3200);
}

function filteredModels() {
  const models = state.overview?.models || [];
  return models.filter(model => {
    const queryMatch = model.name.toLowerCase().includes(state.query.toLowerCase());
    const statusMatch = state.filter === "all" || model.status === state.filter;
    return queryMatch && statusMatch;
  }).sort((left, right) => {
    if (state.sort === "name") return left.name.localeCompare(right.name);
    const priority = (statusPriority[left.status] ?? 99) - (statusPriority[right.status] ?? 99);
    return priority || left.name.localeCompare(right.name);
  });
}

function renderRows() {
  const models = filteredModels();
  const body = $("#taskRows");
  $("#emptyState").classList.toggle("hidden", models.length > 0);
  const existing = new Map([...body.querySelectorAll("tr[data-name]")].map(row => [row.dataset.name, row]));
  const activeNames = new Set(models.map(model => model.name));
  const desiredRows = [];

  models.forEach(model => {
    const [label, badgeClass] = statusInfo[model.status] || [model.status, "waiting"];
    const record = model.download;
    const isPaused = model.status === "paused";
    const isRecording = model.status === "recording";
    const filePath = record?.output_file || "";
    const rowKey = modelRowKey(model);
    const avatarContent = model.avatar_url
      ? `<img src="${escapeHtml(model.avatar_url)}" alt="">`
      : escapeHtml(model.name.slice(0, 2));
    const primaryAction = isPaused
      ? `<button class="icon-btn" data-action="resume" data-name="${escapeHtml(model.name)}" title="恢复监控">▶</button>`
      : `<button class="icon-btn" data-action="pause" data-name="${escapeHtml(model.name)}" title="${isRecording ? "停止并暂停" : "暂停监控"}">Ⅱ</button>`;
    const checkAction = (!isPaused && !isRecording)
      ? `<button class="icon-btn" data-action="check" data-name="${escapeHtml(model.name)}" title="立即检查">↻</button>`
      : "";
    const html = `<tr data-name="${escapeHtml(model.name)}" data-row-key="${escapeHtml(rowKey)}">
      <td><div class="model-cell"><button type="button" class="avatar" data-avatar-name="${escapeHtml(model.name)}" title="点击设置头像">${avatarContent}</button><div><span class="model-name">${escapeHtml(model.name)}</span></div></div></td>
      <td><span class="badge ${badgeClass}">${label}</span></td>
      <td>${formatDate(record?.started_at)}</td>
      <td><span class="duration" data-start="${escapeHtml(record?.started_at || "")}" data-end="${escapeHtml(record?.ended_at || "")}">${duration(record?.started_at, record?.ended_at)}</span></td>
      <td class="file-cell" title="${escapeHtml(filePath)}"><span class="file-name">${escapeHtml(filename(filePath))}</span><small>${record ? escapeHtml(record.status) : "等待首次录制"}</small></td>
      <td><div class="row-actions">${checkAction}${primaryAction}<button class="icon-btn delete" data-action="delete" data-name="${escapeHtml(model.name)}" title="删除主播">×</button></div></td>
    </tr>`;
    let row = existing.get(model.name);
    if (!row || row.dataset.rowKey !== rowKey) {
      const template = document.createElement("template");
      template.innerHTML = html.trim();
      const nextRow = template.content.firstElementChild;
      if (row) row.replaceWith(nextRow);
      row = nextRow;
    }
    desiredRows.push(row);
  });

  existing.forEach((row, name) => {
    if (!activeNames.has(name)) row.remove();
  });

  let marker = body.firstElementChild;
  desiredRows.forEach(row => {
    if (row === marker) {
      marker = marker.nextElementSibling;
    } else {
      body.insertBefore(row, marker);
    }
  });
  updateDurations();
}

function updateDurations() {
  document.querySelectorAll(".duration[data-start]").forEach(node => {
    node.textContent = duration(node.dataset.start, node.dataset.end || null);
  });
}

function updateNextCheck(syncFromOverview = false) {
  const data = state.overview;
  if (!data) return;
  if (syncFromOverview) {
    nextCheckClock.sync(data.next_check_at, data.monitoring_paused);
  }
  if (!data.next_check_at || data.monitoring_paused) {
    $("#nextCheck").textContent = data.monitoring_paused ? "已暂停" : "等待中";
    return;
  }
  const remain = nextCheckClock.remaining ?? 0;
  $("#nextCheck").textContent = remain < 60 ? `${remain} 秒` : `${Math.floor(remain / 60)} 分 ${remain % 60} 秒`;
}

function render() {
  const data = state.overview;
  if (!data) return;
  $("#activeCount").textContent = data.active_downloads;
  $("#totalCount").textContent = data.total_models;
  $("#listCaption").textContent = `名单中共 ${data.total_models} 位主播，${data.active_downloads} 个录制任务运行中`;

  const diskPercent = data.disk.percent;
  $("#diskUsage").textContent = diskPercent == null ? "不可用" : `${diskPercent}%`;
  $("#diskBar").style.width = `${Math.min(100, diskPercent || 0)}%`;

  const diskTooltip = $(".disk-tooltip-box");
  if (diskTooltip) {
    if (diskPercent == null) {
      $("#tooltipUsedTotal").textContent = "不可用";
      $("#tooltipFree").textContent = data.disk.error || "获取失败";
      $("#tooltipPath").textContent = data.disk.path || "未知";
      diskTooltip.classList.remove("low-space");
    } else {
      const freeBytes = data.disk.free || 0;
      const totalBytes = data.disk.total || 0;
      const usedBytes = Math.max(0, totalBytes - freeBytes);
      $("#tooltipUsedTotal").textContent = `${formatBytes(usedBytes)} / ${formatBytes(totalBytes)}`;
      $("#tooltipFree").textContent = formatBytes(freeBytes);
      $("#tooltipPath").textContent = data.disk.path || "—";
      
      const threshold = data.disk.threshold || 90;
      if (diskPercent >= threshold) {
        diskTooltip.classList.add("low-space");
      } else {
        diskTooltip.classList.remove("low-space");
      }
    }
  }

  const paused = data.monitoring_paused;
  $("#monitorOrb").classList.toggle("paused", paused);
  $("#monitorTitle").textContent = paused ? "监控已暂停" : "监控运行中";
  $("#toggleMonitorBtn").textContent = paused ? "继续监控" : "暂停监控";
  $("#monitorMeta").textContent = data.last_cycle_at ? `上次检查 ${formatDate(data.last_cycle_at)}` : "等待首次检查";

  const alert = $("#alertBar");
  alert.classList.toggle("hidden", !data.last_error);
  alert.textContent = data.last_error ? `运行提示：${data.last_error}` : "";

  updateNextCheck(true);
  renderRows();
}

async function refresh(silent = true) {
  try {
    state.overview = await api("/api/overview");
    render();
  } catch (error) {
    if (!silent) toast(error.message, true);
  }
}

async function act(path, success, options = { method: "POST" }) {
  if (state.busy) return;
  state.busy = true;
  try {
    await api(path, options);
    toast(success);
    await refresh();
  } catch (error) {
    toast(error.message, true);
  } finally {
    state.busy = false;
  }
}

function openModal(id) {
  $("#" + id).classList.remove("hidden");
  document.body.style.overflow = "hidden";
}

function closeModal(id) {
  $("#" + id).classList.add("hidden");
  document.body.style.overflow = "";
}

$("#addModelBtn").addEventListener("click", () => {
  openModal("addModal");
  setTimeout(() => $("#modelName").focus(), 50);
});
document.querySelectorAll("[data-close]").forEach(button => {
  button.addEventListener("click", () => closeModal(button.dataset.close));
});
document.querySelectorAll(".modal-layer").forEach(layer => {
  layer.addEventListener("click", event => {
    if (event.target === layer) closeModal(layer.id);
  });
});

$("#settingsModal").addEventListener("wheel", event => {
  const scroller = $("#settingsForm .form-grid");
  if (!scroller || $("#settingsModal").classList.contains("hidden")) return;
  scroller.scrollTop += event.deltaY;
  event.preventDefault();
}, { passive: false });

$("#addForm").addEventListener("submit", async event => {
  event.preventDefault();
  const name = $("#modelName").value.trim();
  try {
    await api("/api/models", { method: "POST", body: JSON.stringify({ name }) });
    $("#modelName").value = "";
    closeModal("addModal");
    toast(`已添加 ${name}`);
    await refresh();
  } catch (error) { toast(error.message, true); }
});

$("#taskRows").addEventListener("click", async event => {
  const avatarButton = event.target.closest("[data-avatar-name]");
  if (avatarButton) {
    state.avatarTarget = avatarButton.dataset.avatarName;
    $("#avatarInput").value = "";
    $("#avatarInput").click();
    return;
  }
  const button = event.target.closest("[data-action]");
  if (!button) return;
  const name = button.dataset.name;
  const action = button.dataset.action;
  if (action === "delete") {
    if (!confirm(`删除主播 “${name}”？如果正在录制，任务也会安全停止。`)) return;
    await act(`/api/models/${encodeURIComponent(name)}`, `已删除 ${name}`, { method: "DELETE" });
  } else if (action === "check") {
    await act(`/api/models/${encodeURIComponent(name)}/check`, `正在检查 ${name}`);
  } else if (action === "pause") {
    await act(`/api/models/${encodeURIComponent(name)}/pause`, `已暂停 ${name}`);
  } else if (action === "resume") {
    await act(`/api/models/${encodeURIComponent(name)}/resume`, `已恢复 ${name}`);
  }
});

$("#searchInput").addEventListener("input", event => {
  state.query = event.target.value;
  renderRows();
});
$("#statusFilter").addEventListener("change", event => {
  state.filter = event.target.value;
  renderRows();
});
$("#sortBy").value = state.sort;
$("#sortBy").addEventListener("change", event => {
  state.sort = event.target.value;
  try { localStorage.setItem("cb-sort", state.sort); } catch (_) {}
  renderRows();
});
$("#checkAllBtn").addEventListener("click", () => act("/api/monitor/check", "已安排立即检查"));
$("#toggleMonitorBtn").addEventListener("click", () => {
  const paused = state.overview?.monitoring_paused;
  act(paused ? "/api/monitor/resume" : "/api/monitor/pause", paused ? "监控已继续" : "监控已暂停");
});
$("#stopAllBtn").addEventListener("click", () => {
  if ((state.overview?.active_downloads || 0) === 0) return toast("当前没有录制任务");
  if (confirm("停止全部录制？对应主播会进入暂停状态。")) {
    act("/api/downloads/stop", "全部录制任务已停止");
  }
});

$("#openSettings").addEventListener("click", async () => {
  try {
    const settings = await api("/api/settings");
    $("#downloadDirectory").value = settings.download_directory;
    $("#minSleep").value = settings.min_sleep_seconds;
    $("#maxSleep").value = settings.max_sleep_seconds;
    $("#diskThreshold").value = settings.disk_usage_threshold;
    $("#apiUrl").value = settings.api_url;
    $("#proxyEnabled").checked = settings.proxy_enabled;
    $("#proxyUrl").value = settings.proxy_url || "http://127.0.0.1:7890";
    $("#webUsername").value = settings.web_username || "admin";
    $("#webPassword").value = "";
    syncProxyField();
    openModal("settingsModal");
  } catch (error) { toast(error.message, true); }
});

function syncProxyField() {
  const enabled = $("#proxyEnabled").checked;
  $("#proxyUrl").disabled = !enabled;
  $("#proxyUrlField").classList.toggle("is-disabled", !enabled);
}

$("#proxyEnabled").addEventListener("change", syncProxyField);
syncProxyField();

$("#settingsForm").addEventListener("submit", async event => {
  event.preventDefault();
  const payload = {
    download_directory: $("#downloadDirectory").value.trim(),
    min_sleep_seconds: Number($("#minSleep").value),
    max_sleep_seconds: Number($("#maxSleep").value),
    disk_usage_threshold: Number($("#diskThreshold").value),
    api_url: $("#apiUrl").value.trim(),
    proxy_enabled: $("#proxyEnabled").checked,
    proxy_url: $("#proxyUrl").value.trim(),
    web_username: $("#webUsername").value.trim(),
    web_password: $("#webPassword").value,
  };
  try {
    await api("/api/settings", { method: "PUT", body: JSON.stringify(payload) });
    closeModal("settingsModal");
    toast("设置已保存并生效");
    await refresh();
  } catch (error) { toast(error.message, true); }
});

function applyTheme(theme) {
  const resolved = theme === "light" ? "light" : "dark";
  document.documentElement.dataset.theme = resolved;
  const button = $("#themeToggle");
  if (button) {
    button.innerHTML = resolved === "dark" ? "<span>☀</span> 浅色" : "<span>☾</span> 深色";
    button.setAttribute("aria-label", resolved === "dark" ? "切换浅色主题" : "切换深色主题");
  }
  try { localStorage.setItem("cb-theme", resolved); } catch (_) {}
}

$("#themeToggle").addEventListener("click", () => {
  applyTheme(document.documentElement.dataset.theme === "light" ? "dark" : "light");
});
applyTheme(document.documentElement.dataset.theme);

$("#avatarInput").addEventListener("change", async event => {
  const file = event.target.files?.[0];
  const name = state.avatarTarget;
  if (!file || !name) return;
  if (file.size > 2 * 1024 * 1024) {
    toast("头像大小不能超过 2 MB", true);
    return;
  }
  try {
    const dataUrl = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result);
      reader.onerror = () => reject(new Error("图片读取失败"));
      reader.readAsDataURL(file);
    });
    await api(`/api/models/${encodeURIComponent(name)}/avatar`, {
      method: "POST",
      body: JSON.stringify({ data_url: dataUrl }),
    });
    toast(`已更新 ${name} 的头像`);
    await refresh();
  } catch (error) {
    toast(error.message, true);
  } finally {
    state.avatarTarget = null;
    event.target.value = "";
  }
});

$("#logoutBtn").addEventListener("click", async () => {
  try {
    await fetch("/api/auth/logout", { method: "POST" });
  } finally {
    window.location.replace("/login");
  }
});

function applySidebar(collapsed) {
  const shell = $("#appShell");
  const button = $("#sidebarToggle");
  shell.classList.toggle("sidebar-collapsed", collapsed);
  button.setAttribute("aria-label", collapsed ? "展开侧栏" : "收起侧栏");
  button.setAttribute("title", collapsed ? "展开侧栏" : "收起侧栏");
  try { localStorage.setItem("cb-sidebar-collapsed", collapsed ? "1" : "0"); } catch (_) {}
}

let initialSidebarCollapsed = false;
try { initialSidebarCollapsed = localStorage.getItem("cb-sidebar-collapsed") === "1"; } catch (_) {}
$("#sidebarToggle").addEventListener("click", () => {
  applySidebar(!$("#appShell").classList.contains("sidebar-collapsed"));
});
applySidebar(initialSidebarCollapsed);

$("#tooltipPath").addEventListener("click", () => {
  const path = $("#tooltipPath").textContent;
  if (path && path !== "—" && path !== "未知") {
    navigator.clipboard.writeText(path).then(() => {
      toast("下载路径已复制到剪贴板");
    }).catch(() => {
      toast("复制失败，请手动选择复制", true);
    });
  }
});

document.addEventListener("keydown", event => {
  if (event.key === "Escape") document.querySelectorAll(".modal-layer:not(.hidden)").forEach(layer => closeModal(layer.id));
});

refresh(false);
setInterval(() => refresh(true), 2000);
setInterval(() => {
  if (!state.overview) return;
  updateDurations();
  nextCheckClock.tick();
  updateNextCheck();
}, 1000);
