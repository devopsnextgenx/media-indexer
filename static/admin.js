const REFRESH_MS = 5000;

const SVG_ICONS = {
    indexing: `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/><circle cx="11" cy="13" r="3"/><path d="m14 16 2.5 2.5"/></svg>`,
    llm_parse: `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m12 3-1.912 5.813a2 2 0 0 1-1.275 1.275L3 12l5.813 1.912a2 2 0 0 1 1.275 1.275L12 21l1.912-5.813a2 2 0 0 1 1.275-1.275L21 12l-5.813-1.912a2 2 0 0 1-1.275-1.275L12 3z"/><path d="M5 3v4M3 5h4M19 17v4M17 19h4"/></svg>`,
    duplicate_detect: `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>`,
    spinner: `<svg class="spin-icon" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"><path d="M21 12a9 9 0 1 1-6.219-8.56"/></svg>`,
    pause: `<svg viewBox="0 0 24 24" width="13" height="13" fill="currentColor"><rect x="6" y="4" width="4" height="16" rx="1"/><rect x="14" y="4" width="4" height="16" rx="1"/></svg>`,
    resume: `<svg viewBox="0 0 24 24" width="13" height="13" fill="currentColor"><path d="M8 5v14l11-7z"/></svg>`,
    cancel: `<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"><path d="M18 6L6 18M6 6l12 12"/></svg>`,
    trash: `<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>`,
    folder: `<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/></svg>`
};

function getIcon(name) {
    return SVG_ICONS[name] || "";
}

function hashString(str) {
    let hash = 0;
    if (!str) return 0;
    for (let i = 0; i < str.length; i++) {
        hash = (hash << 5) - hash + str.charCodeAt(i);
        hash |= 0;
    }
    return Math.abs(hash);
}

function dotClass(healthy) {
    if (healthy === true) return "ok";
    if (healthy === false) return "bad";
    return "unknown";
}

function providerTableRow(data) {
    const healthyCount = data.healthy_endpoints || 0;
    const totalCount = data.total_endpoints || 0;
    const allHealthy = data.all_healthy === true;
    const healthClass = totalCount === 0 || healthyCount === 0
        ? "bad"
        : allHealthy ? "ok" : "partial";
    const healthText = totalCount === 0
        ? "No endpoints"
        : `${healthyCount}/${totalCount} healthy`;
    const stats = data.stats || {};
    const successful = stats.successful_requests || 0;
    const failed = stats.failed_requests || 0;
    const totalRequests = stats.total_requests || 0;
    const activeRequests = stats.requests_in_progress || 0;
    const persistedStats = data.persistent_stats || {};
    const currentFile = activeRequests > 0 ? stats.current_file : "";
    const liveAvgTime = totalRequests > 0
        ? `${Number(stats.avg_time_per_request || 0).toFixed(1)}s`
        : "—";
    const persistedAvgTime = Number(persistedStats.avg_time_per_request || 0);
    const persistedSuccess = persistedStats.successful_requests || 0;
    const persistedFailed = persistedStats.failed_requests || 0;
    const persistedCount = persistedSuccess + persistedFailed;
    const avgTimeText = persistedCount
        ? `${liveAvgTime} live · ${persistedAvgTime.toFixed(1)}s saved`
        : `${liveAvgTime} live`;

    const epsHtml = (data.endpoints || [])
        .map(e => {
            const detail = e.last_error
                ? `<span class="provider-endpoint-error" title="${escapeHtml(e.last_error)}">unhealthy</span>`
                : "";
            return `<div class="provider-endpoint">
                <span class="status-dot ${dotClass(e.healthy)}" aria-label="${e.healthy ? "Healthy" : "Unhealthy"}"></span>
                <code title="${escapeHtml(e.endpoint)}">${escapeHtml(e.endpoint)}</code>
                ${detail}
            </div>`;
        })
        .join("");

    return `<tr>
        <td class="provider-name-cell">${escapeHtml(data.provider || "unknown")}</td>
        <td><code>${escapeHtml(data.model || "—")}</code></td>
        <td><span class="provider-health-pill ${healthClass}">${healthText}</span></td>
        <td class="provider-endpoints-cell">${epsHtml || "—"}</td>
        <td>${activeRequests}</td>
        <td>${totalRequests}<small>${persistedCount} saved</small></td>
        <td class="provider-success-count">${successful}<small>${persistedSuccess} saved</small></td>
        <td class="provider-failed-count">${failed}<small>${persistedFailed} saved</small></td>
        <td>${avgTimeText}</td>
        <td class="provider-current-file" title="${escapeHtml(currentFile)}">${escapeHtml(currentFile || "—")}</td>
    </tr>`;
}

function serviceCard(name, ok, detail) {
    return `<div class="status-card">
        <div class="status-title"><span class="status-dot ${dotClass(ok)}"></span>${name}</div>
        <div class="status-detail">${detail || ""}</div>
    </div>`;
}

function ollamaCard(entry) {
    const detail = entry.healthy === false
        ? (entry.last_error || "unreachable")
        : "reachable";
    return `<div class="status-card">
        <div class="status-title"><span class="status-dot ${dotClass(entry.healthy)}"></span>${entry.endpoint}</div>
        <div class="status-detail">${detail}</div>
    </div>`;
}

function populateMountSelects(mounts) {
    for (const id of ["llm-mount-select", "dup-mount-select"]) {
        const sel = document.getElementById(id);
        if (!sel) continue;
        const current = sel.value;
        const allMountsOption = sel.options[0];
        const mountOptions = mounts.map(m => {
            const opt = document.createElement("option");
            opt.value = m; opt.textContent = m;
            return opt;
        });
        sel.replaceChildren(allMountsOption, ...mountOptions);
        if (mounts.includes(current)) sel.value = current;
    }
}

function renderJobsTable(jobs) {
    const tbody = document.getElementById("jobs-tbody");
    tbody.innerHTML = "";
    if (!jobs || !jobs.length) {
        tbody.innerHTML = `<tr><td colspan="11" class="empty-state">No background jobs active.</td></tr>`;
        return;
    }
    for (const job of jobs) {
        const tr = document.createElement("tr");
        const progress = job.total_items
            ? `${job.processed_items || 0} / ${job.total_items}`
            : `${job.processed_items || 0}`;
        const canPause = job.status === "RUNNING" || job.status === "PENDING";
        const canResume = job.status === "PAUSED" || job.status === "FAILED";
        const canCancel = job.status === "RUNNING" || job.status === "PENDING" || job.status === "PAUSED";
        const canDelete = job.status === "COMPLETED" || job.status === "FAILED" || job.status === "CANCELLED";
        const eta = job.eta_seconds != null ? formatDuration(job.eta_seconds) : "—";
        
        // Current file being processed (for llm_parse jobs)
        const currentFile = job.current_file ? `<span class="current-file" title="${escapeHtml(job.current_file)}">${escapeHtml(job.current_file)}</span>` : "—";
        // Provider that handled the last request
        const providerUsed = job.provider_used && job.provider_used !== "" 
            ? `<span class="provider-badge">${escapeHtml(job.provider_used.includes("/") ? job.provider_used.split("/")[0] : job.provider_used)}</span>` 
            : "—";
        
        tr.innerHTML = `
            <td><code>${escapeHtml(job.job_id)}</code></td>
            <td>${escapeHtml(job.job_type)}</td>
            <td>${escapeHtml(job.mount_name || "all")}</td>
            <td><span class="job-status-pill ${job.status}">${job.status}</span></td>
            <td>${eta}</td>
            <td>${progress}</td>
            <td>${job.failed_items || 0}</td>
            <td>${currentFile}</td>
            <td>${providerUsed}</td>
            <td>${formatDate(job.updated_at)}</td>
            <td>
                <div class="job-actions-cell">
                    ${canPause ? `<button class="btn-job-action btn-job-pause" data-action="pause" data-job="${escapeHtml(job.job_id)}" title="Pause Job">${getIcon('pause')} <span>Pause</span></button>` : ""}
                    ${canResume ? `<button class="btn-job-action btn-job-resume" data-action="resume" data-job="${escapeHtml(job.job_id)}" title="Resume Job">${getIcon('resume')} <span>Resume</span></button>` : ""}
                    ${canCancel ? `<button class="btn-job-action btn-job-cancel" data-action="cancel" data-job="${escapeHtml(job.job_id)}" title="Cancel Job">${getIcon('cancel')} <span>Cancel</span></button>` : ""}
                    ${canDelete ? `<button class="btn-job-action btn-job-delete" data-action="delete" data-job="${escapeHtml(job.job_id)}" title="Delete Job">${getIcon('trash')} <span>Delete</span></button>` : ""}
                </div>
            </td>`;
        tbody.appendChild(tr);
    }
    tbody.querySelectorAll("button[data-action]").forEach(btn => {
        btn.addEventListener("click", async () => {
            const action = btn.dataset.action;
            const jobId = btn.dataset.job;
            if (action === "delete") {
                if (!confirm(`Delete job ${jobId}? This cannot be undone.`)) return;
                const res = await fetch(`/api/admin/jobs/${encodeURIComponent(jobId)}`, { method: "DELETE" });
                if (!res.ok) {
                    const data = await res.json().catch(() => ({}));
                    alert(data.detail || "Failed to delete job");
                }
                refresh();
                return;
            }
            await fetch(`/api/admin/jobs/${encodeURIComponent(jobId)}/${action}`, { method: "POST" });
            refresh();
        });
    });
}

function renderBacklog(backlog) {
    const el = document.getElementById("llm-backlog-list");
    const entries = Object.entries(backlog || {});
    if (!entries.length) {
        el.innerHTML = `<span class="admin-hint">No backlog data (MySQL disabled?)</span>`;
        return;
    }
    el.innerHTML = entries
        .map(([mount, count]) => {
            const colorIdx = hashString(mount) % 8;
            return `<div class="backlog-pill tag-color-${colorIdx}">
                <span class="backlog-pill-icon">${getIcon('folder')}</span>
                <span class="mount-name">${escapeHtml(mount)}</span>
                <span class="count-badge">${count} unparsed</span>
            </div>`;
        })
        .join("");
}

function formatDuration(seconds) {
    if (seconds == null || seconds < 0) return "—";
    if (seconds < 60) return `< 1m`;
    const m = Math.floor(seconds / 60);
    const s = Math.floor(seconds % 60);
    if (m < 60) return `≈ ${m}m ${s}s`;
    const h = Math.floor(m / 60);
    const rm = m % 60;
    return `≈ ${h}h ${rm}m`;
}

// ---- Mount Actions Table & Console ----
const MOUNT_ACTION_CONSOLE = document.getElementById("mount-action-console");
const MOUNT_ACTION_LOG = document.getElementById("mount-action-log");
const MOUNT_ACTION_STATUS = document.getElementById("mount-action-status");
const MOUNT_ACTION_CLEAR = document.getElementById("mount-action-clear");
const MOUNT_ACTION_HIDE = document.getElementById("mount-action-hide");
const MOUNT_ACTIONS_TBODY = document.getElementById("mount-actions-tbody");

let mountActionStream = null;
let mountActionPollInterval = null;
let mountActionJobId = null;
let mountActionType = null;
let mountActionMount = null;

function escapeHtml(str) {
    if (!str) return "";
    return String(str).replace(/[&<>"']/g, function(m) {
        if (m === '&') return '&amp;';
        if (m === '<') return '&lt;';
        if (m === '>') return '&gt;';
        if (m === '"') return '&quot;';
        if (m === "'") return '&#39;';
        return m;
    });
}

function formatDate(iso) {
    if (!iso) return "—";
    try { 
        const date = new Date(iso);
        if (isNaN(date.getTime())) return iso;
        return date.toLocaleString(undefined, {
            month: 'short',
            day: 'numeric',
            hour: '2-digit',
            minute: '2-digit',
            second: '2-digit'
        }); 
    } catch { 
        return iso; 
    }
}

function actionStatusBadge(status) {
    const cls = (status || "unknown").toLowerCase();
    return `<span class="job-status-pill ${cls}">${status || "—"}</span>`;
}

function renderMountActionsTable(statuses) {
    const mounts = statuses.mounts || [];
    const data = statuses.statuses || {};

    let html = "";
    for (const mount of mounts) {
        const row = data[mount] || {};
        const idx = row.indexing || null;
        const llm = row.llm_parse || null;
        const dup = row.duplicate_detect || null;

        const idxRunning = idx && ["RUNNING", "PENDING"].includes(idx.status?.toUpperCase());
        const llmRunning = llm && ["RUNNING", "PENDING"].includes(llm.status?.toUpperCase());
        const dupRunning = dup && ["RUNNING", "PENDING"].includes(dup.status?.toUpperCase());

        // Format LLM status with additional info
        function formatLlmStatus(llmData) {
            if (!llmData) return actionStatusBadge("—");
            const status = actionStatusBadge(llmData.status);
            let extraInfo = "";
            if (llmRunning && llmData.current_file) {
                const shortFile = llmData.current_file.length > 30 
                    ? "..." + llmData.current_file.slice(-27) 
                    : llmData.current_file;
                const provider = llmData.provider_used
                    ? ` · requesting ${escapeHtml(llmData.provider_used)}`
                    : "";
                extraInfo = `<span class="action-current-file" title="${escapeHtml(llmData.current_file)}">${escapeHtml(shortFile)}${provider}</span>`;
            }
            return `<div class="action-status-wrap">${status}${extraInfo}</div>`;
        }

        // Format duplicate status with progress
        function formatDupStatus(dupData) {
            if (!dupData) return actionStatusBadge("—");
            const status = actionStatusBadge(dupData.status);
            let extraInfo = "";
            if (dupData.processed_items != null && dupData.total_items > 0) {
                const pct = Math.round((dupData.processed_items / dupData.total_items) * 100);
                extraInfo = `<span class="action-progress">${pct}%</span>`;
            }
            return `<div class="action-status-wrap">${status}${extraInfo}</div>`;
        }

        const colorIdx = hashString(mount) % 8;

        html += `<tr>
            <td class="col-mount">
                <div class="mount-name-container">
                    <span class="mount-icon-badge tag-color-${colorIdx}">${getIcon('folder')}</span>
                    <span class="mount-name-text">${escapeHtml(mount)}</span>
                </div>
            </td>
            <td class="col-action">
                <div class="action-cell action-cell-indexing">
                    <div class="action-info">
                        ${actionStatusBadge(idx?.status)}
                        <span class="action-date" title="${escapeHtml(formatDate(idx?.updated_at))}">${formatDate(idx?.updated_at)}</span>
                    </div>
                    <button class="btn-icon-action action-indexing ${idxRunning ? 'is-running' : ''}" data-mount="${escapeHtml(mount)}" data-action="indexing" title="${idxRunning ? 'Indexing in progress...' : 'Start indexing'}" ${idxRunning ? 'disabled' : ''}>
                        ${idxRunning ? getIcon('spinner') : getIcon('indexing')}
                    </button>
                </div>
            </td>
            <td class="col-action">
                <div class="action-cell action-cell-llm">
                    <div class="action-info">
                        ${formatLlmStatus(llm)}
                        <span class="action-date" title="${escapeHtml(formatDate(llm?.updated_at))}">${formatDate(llm?.updated_at)}</span>
                    </div>
                    <button class="btn-icon-action action-llm ${llmRunning ? 'is-running' : ''}" data-mount="${escapeHtml(mount)}" data-action="llm_parse" title="${llmRunning ? 'LLM parse in progress...' : 'Start LLM parse'}" ${llmRunning ? 'disabled' : ''}>
                        ${llmRunning ? getIcon('spinner') : getIcon('llm_parse')}
                    </button>
                </div>
            </td>
            <td class="col-action">
                <div class="action-cell action-cell-dup">
                    <div class="action-info">
                        ${formatDupStatus(dup)}
                        <span class="action-date" title="${escapeHtml(formatDate(dup?.updated_at))}">${formatDate(dup?.updated_at)}</span>
                    </div>
                    <button class="btn-icon-action action-dup ${dupRunning ? 'is-running' : ''}" data-mount="${escapeHtml(mount)}" data-action="duplicate_detect" title="${dupRunning ? 'Duplicate detection in progress...' : 'Start duplicate detection'}" ${dupRunning ? 'disabled' : ''}>
                        ${dupRunning ? getIcon('spinner') : getIcon('duplicate_detect')}
                    </button>
                </div>
            </td>
        </tr>`;
    }
    MOUNT_ACTIONS_TBODY.innerHTML = html || `<tr><td colspan="4" class="empty-state">No mounts configured.</td></tr>`;

    // Attach event listeners to all action buttons
    MOUNT_ACTIONS_TBODY.querySelectorAll(".btn-icon-action").forEach(btn => {
        btn.addEventListener("click", async (e) => {
            const mount = btn.dataset.mount;
            const action = btn.dataset.action;
            await triggerMountAction(mount, action);
        });
    });
}

function formatEta(seconds) {
    if (seconds == null || seconds < 0) return "--";
    const total = Math.round(seconds);
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = total % 60;
    if (h > 0) return `${h}h${String(m).padStart(2, "0")}m`;
    if (m > 0) return `${m}m${String(s).padStart(2, "0")}s`;
    return `${s}s`;
}

async function triggerMountAction(mount, action) {
    cleanupMountAction();

    MOUNT_ACTION_CONSOLE.classList.remove("hidden");
    MOUNT_ACTION_LOG.innerHTML = "";
    MOUNT_ACTION_STATUS.textContent = `Starting ${action} for ${mount}...`;
    mountActionMount = mount;
    mountActionType = action;

    try {
        if (action === "indexing") {
            const res = await fetch(`/api/scan/start?mount_name=${encodeURIComponent(mount)}&rescan_disk=false&incremental_scan=true`, { method: "POST" });
            const data = await res.json();
            if (!res.ok) throw new Error(data.detail || "Failed to start indexing");
            MOUNT_ACTION_STATUS.textContent = `Indexing started for ${mount}. Waiting for progress...`;
            mountActionStream = new EventSource(`/api/scan/stream?mount_name=${encodeURIComponent(mount)}`);
            mountActionStream.onmessage = (event) => {
                let data;
                try { data = JSON.parse(event.data); } catch { return; }
                appendMountLog(data.logs || []);
                const status = data.status || "";
                if (status === "COMPLETED") {
                    MOUNT_ACTION_STATUS.textContent = `Indexing completed for ${mount}.`;
                    cleanupMountAction();
                    refreshMountStatuses();
                } else if (status === "FAILED") {
                    MOUNT_ACTION_STATUS.textContent = `Indexing failed for ${mount}: ${data.error || "unknown error"}`;
                    cleanupMountAction();
                    refreshMountStatuses();
                } else {
                    const pct = data.progress_percentage ?? 0;
                    const eta = data.eta_seconds ? formatEta(data.eta_seconds) : "--";
                    MOUNT_ACTION_STATUS.textContent = `Indexing ${mount}: ${data.media_files || 0}/${data.total_files || 0} (${pct}%) ETA ${eta}`;
                }
            };
            mountActionStream.onerror = () => {
                MOUNT_ACTION_STATUS.textContent = `Indexing stream disconnected for ${mount}.`;
                cleanupMountAction();
                refreshMountStatuses();
            };
        } else {
            let url;
            if (action === "llm_parse") {
                url = `/api/admin/llm-parse/run?mount=${encodeURIComponent(mount)}`;
            } else {
                url = `/api/admin/duplicates/detect-job?mount=${encodeURIComponent(mount)}`;
            }
            const res = await fetch(url, { method: "POST" });
            const data = await res.json();
            if (!res.ok) throw new Error(data.detail || `Failed to start ${action}`);
            const jobId = data.job_id;
            mountActionJobId = jobId;
            MOUNT_ACTION_STATUS.textContent = `Job ${jobId} started. Polling status...`;
            mountActionPollInterval = setInterval(async () => {
                try {
                    const jobRes = await fetch(`/api/admin/jobs/${jobId}`);
                    if (!jobRes.ok) throw new Error("Job not found");
                    const job = await jobRes.json();
                    const status = job.status || "";
                    const processed = job.processed_items || 0;
                    const total = job.total_items || 0;
                    const error = job.last_error || "";
                    const currentFile = job.current_file || "";
                    const providerUsed = job.provider_used || "";
                    if (status === "COMPLETED") {
                        MOUNT_ACTION_STATUS.textContent = `${action} completed for ${mount} (${processed} processed).`;
                        cleanupMountAction();
                        refreshMountStatuses();
                    } else if (status === "FAILED" || status === "CANCELLED") {
                        MOUNT_ACTION_STATUS.textContent = `${action} ${status.toLowerCase()} for ${mount}: ${error || "no error"}`;
                        cleanupMountAction();
                        refreshMountStatuses();
                    } else {
                        const pct = total ? Math.round((processed/total)*100) : 0;
                        let detail = `${action} ${mount}: ${processed}/${total} (${pct}%) - ${status}`;
                        // Add current file and provider info for LLM parse jobs
                        if (action === "llm_parse" && currentFile) {
                            const fileShort = currentFile.length > 40 ? "..." + currentFile.slice(-37) : currentFile;
                            let providerInfo = "";
                            if (providerUsed) {
                                const provName = providerUsed.includes("/") ? providerUsed.split("/")[0] : providerUsed;
                                providerInfo = ` [requesting ${provName}]`;
                            }
                            detail += `\n  ▶ ${fileShort}${providerInfo}`;
                        }
                        MOUNT_ACTION_STATUS.textContent = detail;
                    }
                    if (job.updated_at) {
                        appendMountLog([{ mount, level: "info", ts: job.updated_at, message: `${action} status: ${status}` }]);
                    }
                } catch (err) {
                    // ignore polling errors
                }
            }, 2000);
        }
    } catch (err) {
        MOUNT_ACTION_STATUS.textContent = `Error: ${err.message}`;
        appendMountLog([{ mount, level: "error", message: err.message }]);
        cleanupMountAction();
    }
}

function appendMountLog(entries) {
    if (!entries) return;
    for (const entry of entries) {
        const node = document.createElement("div");
        node.className = `scan-log-line level-${entry.level || "info"}`;
        const ts = entry.ts ? new Date(entry.ts).toLocaleTimeString() : "--:--:--";
        node.innerHTML = `<span class="log-ts">${escapeHtml(ts)}</span><span class="log-mount">[${escapeHtml(entry.mount || "-")}]</span> ${escapeHtml(entry.message || "")}`;
        MOUNT_ACTION_LOG.appendChild(node);
    }
    MOUNT_ACTION_LOG.scrollTop = MOUNT_ACTION_LOG.scrollHeight;
}

function cleanupMountAction() {
    if (mountActionStream) {
        mountActionStream.close();
        mountActionStream = null;
    }
    if (mountActionPollInterval) {
        clearInterval(mountActionPollInterval);
        mountActionPollInterval = null;
    }
    mountActionJobId = null;
    mountActionType = null;
    mountActionMount = null;
    refreshMountStatuses();
}

MOUNT_ACTION_CLEAR.addEventListener("click", () => {
    MOUNT_ACTION_LOG.innerHTML = "";
});

MOUNT_ACTION_HIDE.addEventListener("click", () => {
    MOUNT_ACTION_CONSOLE.classList.add("hidden");
    cleanupMountAction();
});

async function refreshMountStatuses() {
    try {
        const res = await fetch("/api/admin/mounts/status");
        const data = await res.json();
        renderMountActionsTable(data);
    } catch (e) {
        console.error("Failed to fetch mount statuses", e);
    }
}

document.getElementById("btn-refresh-mounts").addEventListener("click", refreshMountStatuses);

async function refresh() {
    try {
        const res = await fetch("/api/admin/status");
        const data = await res.json();

        document.getElementById("services-grid").innerHTML = [
            serviceCard("MySQL", data.mysql.connected, data.mysql.database || data.mysql.error || (data.mysql.enabled ? "" : "disabled")),
            serviceCard("Redis", data.redis.connected, data.redis.error || (data.redis.enabled ? "" : "disabled")),
            serviceCard("Qdrant", data.qdrant.connected, (data.qdrant.collections || []).join(", ") || data.qdrant.error),
            serviceCard("Resource gate", data.resource_gate.free, data.resource_gate.reason),
        ].join("");

        // Render LLM providers
        document.getElementById("providers-tbody").innerHTML =
            (data.providers || []).map(providerTableRow).join("") ||
            `<tr><td colspan="10" class="empty-state">No LLM providers configured in config.yml</td></tr>`;

        const processor = data.download_processor || {};
        const processorButton = document.getElementById("btn-toggle-download-processor");
        const activeProcessor = processor.processor || "legacy";
        const isNats = activeProcessor === "nats";
        if (processorButton) {
            processorButton.dataset.processor = activeProcessor;
            processorButton.classList.toggle("is-nats", isNats);
            processorButton.setAttribute("aria-pressed", String(isNats));
            processorButton.querySelector(".processor-toggle-label").textContent = isNats ? "NATS" : "Legacy";
            processorButton.setAttribute("aria-label", `Use ${isNats ? "legacy" : "NATS"} download processor`);
            processorButton.disabled = !isNats && !processor.nats_enabled;
            processorButton.title = processorButton.disabled
                ? "NATS is disabled in config.yml"
                : `Currently using ${isNats ? "NATS unified downloader" : "legacy local yt-dlp"}`;
        }
        const processorStatus = document.getElementById("download-processor-status");
        if (processorStatus) {
            processorStatus.textContent = isNats
                ? `NATS active: ${processor.nats_url || "configured endpoint"}`
                : "Legacy local yt-dlp active";
        }

        populateMountSelects(data.mounts || []);
        renderBacklog(data.llm_parse_backlog);
        renderJobsTable(data.jobs || []);
    } catch (e) {
        console.error("Failed to refresh admin status", e);
    }

    await refreshMountStatuses();
}

document.getElementById("btn-refresh").addEventListener("click", refresh);

document.getElementById("btn-refresh-providers").addEventListener("click", async () => {
    await fetch("/api/admin/providers/refresh", { method: "POST" });
    refresh();
});

document.getElementById("btn-toggle-download-processor")?.addEventListener("click", async () => {
    const processorButton = document.getElementById("btn-toggle-download-processor");
    processorButton.disabled = true;
    const currentProcessor = processorButton.dataset.processor === "nats" ? "legacy" : "nats";
    const res = await fetch("/api/admin/download-processor", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ processor: currentProcessor })
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
        alert(data.detail || "Unable to change download processor");
    }
    refresh();
});

document.getElementById("btn-start-llm-job").addEventListener("click", async () => {
    const mount = document.getElementById("llm-mount-select").value;
    const qs = mount ? `?mount=${encodeURIComponent(mount)}` : "";
    await fetch(`/api/admin/llm-parse/run${qs}`, { method: "POST" });
    refresh();
});

document.getElementById("btn-start-dup-job").addEventListener("click", async () => {
    const mount = document.getElementById("dup-mount-select").value;
    const qs = mount ? `?mount=${encodeURIComponent(mount)}` : "";
    await fetch(`/api/admin/duplicates/detect-job${qs}`, { method: "POST" });
    refresh();
});

refresh();
setInterval(refresh, REFRESH_MS);