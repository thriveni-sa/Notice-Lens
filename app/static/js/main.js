/**
 * NoticeLens - Main Client-Side Application Script
 * Vanilla JavaScript implementation for SaaS platform interactions.
 */

document.addEventListener("DOMContentLoaded", () => {
    initDashboardShell();
    initSearchAndFilters();
    initSaveNoticeButtons();
    initModals();
    initNoticeUploadUI();
    initDemoLogin();
    initSystemProbes();
    initNotifications();
    initReminderNotificationEngine();
});

/**
 * Escape HTML special characters before injecting text into templates.
 */
function escapeHtml(value) {
    if (value === null || value === undefined) return "";
    return String(value)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
}

/**
 * Toast Notification Utility
 */
function showToast(message, type = "info") {
    let container = document.getElementById("toastContainer");
    if (!container) {
        container = document.createElement("div");
        container.id = "toastContainer";
        container.className = "toast-container";
        document.body.appendChild(container);
    }

    const toast = document.createElement("div");
    toast.className = `toast toast-${type}`;

    let icon = "ℹ️";
    if (type === "success") icon = "✅";
    if (type === "warning") icon = "⚠️";
    if (type === "error") icon = "❌";

    toast.innerHTML = `<span>${icon}</span><span>${escapeHtml(message)}</span>`;
    container.appendChild(toast);

    setTimeout(() => {
        toast.style.opacity = "0";
        toast.style.transform = "translateY(10px)";
        toast.style.transition = "all 0.3s ease";
        setTimeout(() => toast.remove(), 300);
    }, 3200);
}

/**
 * Real-time Notice Search and Category Filtering
 */
function initSearchAndFilters() {
    const searchInput = document.getElementById("noticeSearchInput");
    const categoryPills = document.querySelectorAll(".category-pill-btn");
    const departmentFilter = document.getElementById("departmentFilter");
    const noticeCards = document.querySelectorAll(".notice-card");
    const tableRows = document.querySelectorAll(".notice-table-row");

    if (!searchInput && !categoryPills.length && !departmentFilter) return;

    let activeCategory = "all";
    let activeDepartment = "all";
    let searchQuery = "";

    function filterCards() {
        const query = searchQuery.toLowerCase().trim();

        noticeCards.forEach(card => {
            const title = (card.dataset.title || "").toLowerCase();
            const dept = (card.dataset.department || "").toLowerCase();
            const cat = (card.dataset.category || "").toLowerCase();
            const desc = (card.dataset.description || "").toLowerCase();
            const ext = (card.dataset.extracted || "").toLowerCase();

            const matchesSearch = !query || 
                                  title.includes(query) || 
                                  dept.includes(query) || 
                                  desc.includes(query) || 
                                  ext.includes(query) || 
                                  cat.includes(query);
            const matchesCategory = activeCategory === "all" || cat === activeCategory.toLowerCase();
            const matchesDepartment = activeDepartment === "all" || dept.includes(activeDepartment.toLowerCase());

            if (matchesSearch && matchesCategory && matchesDepartment) {
                card.style.display = "flex";
            } else {
                card.style.display = "none";
            }
        });

        tableRows.forEach(row => {
            const title = (row.dataset.title || "").toLowerCase();
            const dept = (row.dataset.department || "").toLowerCase();
            const cat = (row.dataset.category || "").toLowerCase();

            const matchesSearch = !query || title.includes(query) || dept.includes(query);
            const matchesCategory = activeCategory === "all" || cat === activeCategory.toLowerCase();
            const matchesDepartment = activeDepartment === "all" || dept.includes(activeDepartment.toLowerCase());

            if (matchesSearch && matchesCategory && matchesDepartment) {
                row.style.display = "";
            } else {
                row.style.display = "none";
            }
        });
    }

    if (searchInput) {
        searchInput.addEventListener("input", (e) => {
            searchQuery = e.target.value;
            filterCards();
        });
    }

    categoryPills.forEach(pill => {
        pill.addEventListener("click", () => {
            categoryPills.forEach(p => p.classList.remove("active"));
            pill.classList.add("active");
            activeCategory = pill.dataset.category || "all";
            filterCards();
        });
    });

    if (departmentFilter) {
        departmentFilter.addEventListener("change", (e) => {
            activeDepartment = e.target.value;
            filterCards();
        });
    }
}

/**
 * Notice Bookmark / Save Toggle Handler
 */
function initSaveNoticeButtons() {
    const saveButtons = document.querySelectorAll(".btn-save");

    saveButtons.forEach(btn => {
        btn.addEventListener("click", async (e) => {
            e.preventDefault();
            e.stopPropagation();

            const noticeId = btn.dataset.noticeId;
            const csrfMeta = document.querySelector('meta[name="csrf-token"]');
            const csrfToken = csrfMeta ? csrfMeta.getAttribute('content') : '';
            btn.disabled = true;

            try {
                const response = await fetch(`/api/notices/${noticeId}/toggle-save`, {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json",
                        "X-CSRFToken": csrfToken
                    }
                });
                if (!response.ok) {
                    throw new Error(`HTTP ${response.status}`);
                }
                const data = await response.json();
                if (!data.success) {
                    throw new Error(data.error || "Bookmark toggle failed");
                }
                if (data.saved) {
                    btn.classList.add("saved");
                    btn.innerHTML = `<span>★</span> Saved to Bookmarks`;
                    showToast("Notice bookmarked to your saved collection!", "success");
                } else {
                    btn.classList.remove("saved");
                    btn.innerHTML = `<span>🔖</span> Bookmark & Save Notice`;
                    showToast("Notice removed from your saved bookmarks", "info");
                }
            } catch (err) {
                showToast("Could not update bookmark. Please sign in and try again.", "error");
            } finally {
                btn.disabled = false;
            }
        });
    });
}

/**
 * Modal Handling (Upload Notice, Reminder Settings)
 */
function initModals() {
    const openUploadBtn = document.getElementById("openUploadModalBtn");
    const uploadModal = document.getElementById("uploadModal");
    const closeUploadBtn = document.getElementById("closeUploadModalBtn");

    const openReminderBtn = document.getElementById("openReminderModalBtn");
    const reminderModal = document.getElementById("reminderModal");
    const closeReminderBtn = document.getElementById("closeReminderModalBtn");

    if (openUploadBtn && uploadModal) {
        openUploadBtn.addEventListener("click", () => uploadModal.classList.add("active"));
        if (closeUploadBtn) closeUploadBtn.addEventListener("click", () => uploadModal.classList.remove("active"));
    }

    if (openReminderBtn && reminderModal) {
        openReminderBtn.addEventListener("click", () => reminderModal.classList.add("active"));
        if (closeReminderBtn) closeReminderBtn.addEventListener("click", () => reminderModal.classList.remove("active"));
    }

    // Close when clicking modal backdrop
    window.addEventListener("click", (e) => {
        if (e.target.classList.contains("modal-overlay")) {
            e.target.classList.remove("active");
        }
    });
}

/**
 * Admin Notice Upload UI & Live OCR Feedback
 */
function initNoticeUploadUI() {
    const fileInput = document.getElementById("noticeFileInput");
    const dropzone = document.getElementById("uploadDropzone");
    const feedbackBox = document.getElementById("fileSelectedFeedback");
    const fileNameSpan = document.getElementById("selectedFileName");
    const fileSizeSpan = document.getElementById("selectedFileSize");
    const form = document.getElementById("noticeUploadForm");
    const progressContainer = document.getElementById("uploadProgressContainer");
    const submitBtn = document.getElementById("submitUploadNoticeBtn");

    if (!fileInput) return;

    function formatBytes(bytes) {
        if (bytes === 0) return '0 Bytes';
        const k = 1024;
        const sizes = ['Bytes', 'KB', 'MB', 'GB'];
        const i = Math.floor(Math.log(bytes) / Math.log(k));
        return parseFloat((bytes / Math.pow(k, i)).toFixed(2)) + ' ' + sizes[i];
    }

    function handleFileSelection(file) {
        if (!file) return;

        // Max 16MB check
        const maxBytes = 16 * 1024 * 1024;
        if (file.size > maxBytes) {
            showToast("Selected file exceeds maximum limit of 16MB.", "error");
            fileInput.value = "";
            if (feedbackBox) feedbackBox.style.display = "none";
            return;
        }

        const validExts = [".pdf", ".png", ".jpg", ".jpeg"];
        const lowerName = file.name.toLowerCase();
        const isValidExt = validExts.some(ext => lowerName.endsWith(ext));
        if (!isValidExt) {
            showToast("Unsupported format. Please select a PDF, PNG, or JPG file.", "warning");
            fileInput.value = "";
            if (feedbackBox) feedbackBox.style.display = "none";
            return;
        }

        if (fileNameSpan) fileNameSpan.textContent = file.name;
        if (fileSizeSpan) fileSizeSpan.textContent = formatBytes(file.size);
        if (feedbackBox) feedbackBox.style.display = "block";
    }

    fileInput.addEventListener("change", (e) => {
        if (e.target.files && e.target.files[0]) {
            handleFileSelection(e.target.files[0]);
        }
    });

    if (dropzone) {
        ['dragenter', 'dragover'].forEach(eventName => {
            dropzone.addEventListener(eventName, (e) => {
                e.preventDefault();
                e.stopPropagation();
                dropzone.style.borderColor = 'var(--primary)';
                dropzone.style.background = '#f0f4ff';
            }, false);
        });

        ['dragleave', 'drop'].forEach(eventName => {
            dropzone.addEventListener(eventName, (e) => {
                e.preventDefault();
                e.stopPropagation();
                dropzone.style.borderColor = 'var(--border)';
                dropzone.style.background = 'var(--bg-card)';
            }, false);
        });

        dropzone.addEventListener('drop', (e) => {
            const dt = e.dataTransfer;
            const files = dt.files;
            if (files && files.length > 0) {
                fileInput.files = files;
                handleFileSelection(files[0]);
            }
        });
    }

    if (form) {
        form.addEventListener("submit", (e) => {
            if (!fileInput.files || fileInput.files.length === 0) {
                e.preventDefault();
                showToast("Please choose a notice document to upload.", "warning");
                return;
            }

            if (progressContainer) {
                progressContainer.style.display = "block";
            }
            if (submitBtn) {
                submitBtn.disabled = true;
                submitBtn.innerHTML = `<span>⏳</span> Extracting OCR Intelligence...`;
            }
        });
    }
}

/**
 * Quick Fill Demo Credentials for Login Page
 */
function initDemoLogin() {
    const adminDemoBtn = document.getElementById("fillAdminDemoBtn");
    const studentDemoBtn = document.getElementById("fillStudentDemoBtn");
    const emailInput = document.getElementById("loginEmail");
    const passwordInput = document.getElementById("loginPassword");

    if (adminDemoBtn && emailInput && passwordInput) {
        adminDemoBtn.addEventListener("click", () => {
            emailInput.value = "admin@college.edu";
            passwordInput.value = "AdminPassword123!";
            showToast("Admin credentials loaded. Click 'Sign In' to proceed.", "info");
        });
    }

    if (studentDemoBtn && emailInput && passwordInput) {
        studentDemoBtn.addEventListener("click", () => {
            emailInput.value = "student@college.edu";
            passwordInput.value = "StudentPassword123!";
            showToast("Student credentials loaded. Click 'Sign In' to proceed.", "info");
        });
    }
}

/**
 * Share Notice Link Helper
 */
function shareNotice(title, url) {
    if (navigator.clipboard) {
        navigator.clipboard.writeText(url || window.location.href).then(() => {
            showToast("Notice link copied to clipboard!", "success");
        }).catch(() => {
            showToast("Copied notice link.", "info");
        });
    } else {
        showToast("Notice URL ready: " + window.location.href, "info");
    }
}

/**
 * Verification & System Diagnostics Probes
 */
function initSystemProbes() {
    const pingBtn = document.getElementById("pingBtn");
    const consoleOutput = document.getElementById("consoleOutput");
    const statusDot = document.getElementById("statusDot");
    const statusText = document.getElementById("statusText");
    const latencyDisplay = document.getElementById("latencyDisplay");

    if (!pingBtn) return;

    pingBtn.addEventListener("click", async () => {
        if (statusDot) statusDot.className = "status-dot loading";
        if (statusText) statusText.textContent = "Pinging...";

        const start = performance.now();
        try {
            const resp = await fetch("/api/health");
            const duration = Math.round(performance.now() - start);
            const data = await resp.json();

            if (statusDot) statusDot.className = "status-dot online";
            if (statusText) statusText.textContent = "Operational (200 OK)";
            if (latencyDisplay) latencyDisplay.textContent = `Latency: ${duration} ms`;
            if (consoleOutput) {
                consoleOutput.textContent = `[${new Date().toLocaleTimeString()}] HEALTH PROBE SUCCESS:\n` + JSON.stringify(data, null, 2);
            }
        } catch (e) {
            if (statusDot) statusDot.className = "status-dot error";
            if (statusText) statusText.textContent = "Error";
            if (consoleOutput) consoleOutput.textContent = `Error connecting to API: ${e.message}`;
        }
    });
}

/**
 * In-App Notifications Dropdown & Real-Time Alert Manager
 */
function initNotifications() {
    const bellBtn = document.getElementById("notificationBellBtn");
    const dropdown = document.getElementById("notificationDropdown");
    const container = document.getElementById("notificationListContainer");
    const countBadge = document.getElementById("notificationCountBadge");
    const markAllBtn = document.getElementById("markAllReadBtn");

    if (!bellBtn || !dropdown) return;

    const csrfMeta = document.querySelector('meta[name="csrf-token"]');
    const csrfToken = csrfMeta ? csrfMeta.getAttribute('content') : '';

    function updateBadge(unreadCount) {
        if (!countBadge) return;
        if (unreadCount > 0) {
            countBadge.textContent = unreadCount;
            countBadge.style.display = "flex";
        } else {
            countBadge.style.display = "none";
        }
    }

    async function loadNotifications() {
        if (!container) return;
        container.innerHTML = '<p style="font-size: 0.8rem; color: var(--text-muted); text-align: center; padding: 1rem 0;">Loading alerts...</p>';

        try {
            const resp = await fetch("/api/notifications");
            if (!resp.ok) throw new Error("Failed to load notifications");
            const data = await resp.json();

            updateBadge(data.unread_count);

            if (!data.data || data.data.length === 0) {
                container.innerHTML = `
                    <div style="text-align: center; padding: 1.5rem 0.5rem; color: var(--text-muted);">
                        <div style="font-size: 1.5rem; margin-bottom: 0.25rem;">🎉</div>
                        <div style="font-size: 0.82rem; font-weight: 600;">All caught up!</div>
                        <p style="font-size: 0.75rem; margin: 0;">No active alerts or upcoming deadlines.</p>
                    </div>`;
                return;
            }

            container.innerHTML = "";
            data.data.forEach(item => {
                const itemDiv = document.createElement("div");
                itemDiv.className = `notification-item ${item.is_read ? 'read' : 'unread'}`;
                itemDiv.style.padding = "0.6rem 0.5rem";
                itemDiv.style.borderBottom = "1px solid var(--border-light)";
                itemDiv.style.display = "flex";
                itemDiv.style.gap = "0.5rem";
                itemDiv.style.alignItems = "flex-start";
                if (!item.is_read) {
                    itemDiv.style.background = "#f8faff";
                }

                const icon = item.notification_type === "deadline" ? "⏰" : (item.notification_type === "event" ? "📅" : "🔔");
                const noticeIdNum = item.notice_id ? parseInt(item.notice_id, 10) : null;
                const safeTitle = escapeHtml(item.title);
                const safeMessage = escapeHtml(item.message);
                const safeDate = item.created_at ? escapeHtml(new Date(item.created_at).toLocaleDateString()) : '';

                itemDiv.innerHTML = `
                    <span style="font-size: 1.1rem; line-height: 1;">${icon}</span>
                    <div style="flex: 1; min-width: 0;">
                        <div style="font-size: 0.82rem; font-weight: ${item.is_read ? '500' : '700'}; color: var(--navy-900);">
                            ${safeTitle}
                        </div>
                        <div style="font-size: 0.75rem; color: var(--navy-700); margin-top: 0.15rem; line-height: 1.35;">
                            ${safeMessage}
                        </div>
                        <div style="display: flex; justify-content: space-between; align-items: center; margin-top: 0.35rem; font-size: 0.7rem; color: var(--text-muted);">
                            <span>${safeDate}</span>
                            <div style="display: flex; gap: 0.45rem;">
                                ${noticeIdNum ? `<a href="/notices/${noticeIdNum}" class="notif-view-link" data-id="${item.id}" data-read="${item.is_read ? '1' : '0'}" style="color: var(--primary); font-weight: 600;">View</a>` : ''}
                                ${!item.is_read ? `<button type="button" class="mark-single-read-btn" data-id="${item.id}" style="background: none; border: none; color: var(--text-muted); cursor: pointer; text-decoration: underline; font-size: 0.7rem;">Dismiss</button>` : ''}
                            </div>
                        </div>
                    </div>
                `;

                container.appendChild(itemDiv);
            });

            // Mark unread notifications as read when clicking View
            container.querySelectorAll(".notif-view-link").forEach(link => {
                link.addEventListener("click", () => {
                    if (link.dataset.read === "0") {
                        fetch(`/api/notifications/${link.dataset.id}/read`, {
                            method: "POST",
                            keepalive: true,
                            headers: {
                                "Content-Type": "application/json",
                                "X-CSRFToken": csrfToken
                            }
                        }).catch(() => {});
                    }
                });
            });

            // Bind single read buttons
            container.querySelectorAll(".mark-single-read-btn").forEach(btn => {
                btn.addEventListener("click", async (e) => {
                    e.stopPropagation();
                    const notifId = btn.dataset.id;
                    try {
                        const r = await fetch(`/api/notifications/${notifId}/read`, {
                            method: "POST",
                            headers: {
                                "Content-Type": "application/json",
                                "X-CSRFToken": csrfToken
                            }
                        });
                        if (r.ok) {
                            const resData = await r.json();
                            updateBadge(resData.unread_count);
                            const row = btn.closest(".notification-item");
                            if (row) {
                                row.style.background = "transparent";
                                btn.remove();
                            }
                        }
                    } catch (err) {
                        console.error("Failed to mark as read:", err);
                    }
                });
            });

        } catch (err) {
            container.innerHTML = '<p style="font-size: 0.8rem; color: var(--danger); text-align: center; padding: 1rem 0;">Error loading alerts.</p>';
        }
    }

    bellBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        const profileMenu = document.getElementById("userProfileMenu");
        const profileBtn = document.getElementById("userProfileBtn");
        if (profileMenu && profileMenu.classList.contains("active")) {
            profileMenu.classList.remove("active");
            if (profileBtn) profileBtn.setAttribute("aria-expanded", "false");
        }

        const isOpen = dropdown.style.display === "block";
        if (isOpen) {
            dropdown.style.display = "none";
            bellBtn.setAttribute("aria-expanded", "false");
        } else {
            dropdown.style.display = "block";
            bellBtn.setAttribute("aria-expanded", "true");
            loadNotifications();
        }
    });

    if (markAllBtn) {
        markAllBtn.addEventListener("click", async (e) => {
            e.stopPropagation();
            try {
                const resp = await fetch("/api/notifications/mark-all-read", {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json",
                        "X-CSRFToken": csrfToken
                    }
                });
                if (resp.ok) {
                    updateBadge(0);
                    if (typeof showToast === "function") {
                        showToast("All notifications marked as read.", "success");
                    }
                    loadNotifications();
                }
            } catch (err) {
                console.error("Failed to mark all as read:", err);
            }
        });
    }

    // Close dropdown on outside click
    document.addEventListener("click", (e) => {
        if (!dropdown.contains(e.target) && !bellBtn.contains(e.target)) {
            dropdown.style.display = "none";
            bellBtn.setAttribute("aria-expanded", "false");
        }
    });
}

/**
 * Shared Dashboard Shell: Responsive Sidebar Drawer & Common Profile Dropdown
 */
function initDashboardShell() {
    const sidebar = document.getElementById("dashboardSidebar");
    const backdrop = document.getElementById("sidebarBackdrop");
    const openBtn = document.getElementById("mobileSidebarToggle");
    const closeBtn = document.getElementById("sidebarCloseBtn");

    function closeSidebar() {
        if (!sidebar) return;
        sidebar.classList.remove("open");
        if (backdrop) backdrop.classList.remove("active");
        if (openBtn) openBtn.setAttribute("aria-expanded", "false");
        document.body.style.overflow = "";
    }

    function openSidebar() {
        if (!sidebar) return;
        sidebar.classList.add("open");
        if (backdrop) backdrop.classList.add("active");
        if (openBtn) openBtn.setAttribute("aria-expanded", "true");
        document.body.style.overflow = "hidden";
    }

    if (openBtn && sidebar) {
        openBtn.addEventListener("click", () => {
            if (sidebar.classList.contains("open")) {
                closeSidebar();
            } else {
                openSidebar();
            }
        });
    }

    if (closeBtn) {
        closeBtn.addEventListener("click", closeSidebar);
    }

    if (backdrop) {
        backdrop.addEventListener("click", closeSidebar);
    }

    window.addEventListener("resize", () => {
        if (window.innerWidth > 1024 && sidebar && sidebar.classList.contains("open")) {
            closeSidebar();
        }
    });

    // Common Header Profile Dropdown
    const profileBtn = document.getElementById("userProfileBtn");
    const profileMenu = document.getElementById("userProfileMenu");

    if (profileBtn && profileMenu) {
        profileBtn.addEventListener("click", (e) => {
            e.stopPropagation();
            const notifDropdown = document.getElementById("notificationDropdown");
            const bellBtn = document.getElementById("notificationBellBtn");
            if (notifDropdown && notifDropdown.style.display === "block") {
                notifDropdown.style.display = "none";
                if (bellBtn) bellBtn.setAttribute("aria-expanded", "false");
            }

            const isOpen = profileMenu.classList.toggle("active");
            profileBtn.setAttribute("aria-expanded", isOpen ? "true" : "false");
        });

        document.addEventListener("click", (e) => {
            if (!profileMenu.contains(e.target) && !profileBtn.contains(e.target)) {
                profileMenu.classList.remove("active");
                profileBtn.setAttribute("aria-expanded", "false");
            }
        });
    }

    // Close open shell drawers/menus with Escape key
    document.addEventListener("keydown", (e) => {
        if (e.key === "Escape") {
            closeSidebar();
            if (profileMenu && profileMenu.classList.contains("active")) {
                profileMenu.classList.remove("active");
                if (profileBtn) profileBtn.setAttribute("aria-expanded", "false");
            }
            const notifDropdown = document.getElementById("notificationDropdown");
            const bellBtn = document.getElementById("notificationBellBtn");
            if (notifDropdown && notifDropdown.style.display === "block") {
                notifDropdown.style.display = "none";
                if (bellBtn) bellBtn.setAttribute("aria-expanded", "false");
            }
        }
    });
}

/**
 * Proactive Student Deadline Reminder Notification Engine:
 * - Registers /sw.js Service Worker for browser notifications
 * - Polls /api/notifications/poll every 10s + on focus/visibility
 * - Surfaces non-duplicate In-App Reminder Popup Alert + Desktop Notification API (with denied fallback)
 */
function initReminderNotificationEngine() {
    const userRole = document.body?.dataset?.userRole || "";
    const userId = document.body?.dataset?.userId || "";
    if (userRole !== "student" || !userId) return;

    let swReg = null;
    if ("serviceWorker" in navigator) {
        navigator.serviceWorker.register("/sw.js", { scope: "/" }).then((reg) => {
            swReg = reg;
        }).catch(() => {});
    }

    const storageKey = `nl_seen_notif_ids_${userId}`;
    function getSeenSet() {
        try {
            const raw = localStorage.getItem(storageKey);
            const arr = raw ? JSON.parse(raw) : [];
            return new Set(Array.isArray(arr) ? arr : []);
        } catch {
            return new Set();
        }
    }
    function markSeen(id) {
        try {
            const s = getSeenSet();
            s.add(id);
            const trimmed = Array.from(s).slice(-100);
            localStorage.setItem(storageKey, JSON.stringify(trimmed));
        } catch {}
    }

    function showInAppReminderPopup(notif) {
        let stack = document.getElementById("nlReminderPopupStack");
        if (!stack) {
            stack = document.createElement("div");
            stack.id = "nlReminderPopupStack";
            stack.className = "nl-reminder-popup-stack";
            document.body.appendChild(stack);
        }

        const card = document.createElement("div");
        card.className = "nl-reminder-popup-card";
        card.setAttribute("role", "alert");
        const targetUrl = notif.notice_id ? `/notices/${notif.notice_id}` : "/student/reminders";

        card.innerHTML = `
            <div class="nl-reminder-popup-head">
                <span>⏰ Deadline Reminder Alert</span>
                <button type="button" class="nl-reminder-popup-close" aria-label="Dismiss reminder">&times;</button>
            </div>
            <div class="nl-reminder-popup-title">${escapeHtml(notif.title)}</div>
            <div class="nl-reminder-popup-msg">${escapeHtml(notif.message)}</div>
            <div class="nl-reminder-popup-actions">
                <a href="${targetUrl}" class="nl-reminder-popup-link">Open Notice &rarr;</a>
                <button type="button" class="nl-reminder-popup-ack">Mark Read</button>
            </div>
        `;

        const csrfToken = document.querySelector('meta[name="csrf-token"]')?.getAttribute("content") || "";
        const dismiss = () => card.remove();
        card.querySelector(".nl-reminder-popup-close").addEventListener("click", dismiss);
        card.querySelector(".nl-reminder-popup-ack").addEventListener("click", async () => {
            try {
                await fetch(`/api/notifications/${notif.id}/read`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken }
                });
            } catch {}
            dismiss();
            pollDueReminders();
        });

        stack.appendChild(card);
        setTimeout(() => {
            if (card.parentNode) card.remove();
        }, 20000);
    }

    function dispatchBrowserOrInApp(notif) {
        const targetUrl = notif.notice_id ? `/notices/${notif.notice_id}` : "/student/reminders";
        // Always show visible In-App popup inside NoticeLens (works seamlessly even if permission is denied)
        showInAppReminderPopup(notif);

        if ("Notification" in window && Notification.permission === "granted") {
            const tag = `noticelens-notif-${notif.id}`;
            if (swReg && swReg.active) {
                swReg.active.postMessage({
                    type: "SHOW_REMINDER",
                    title: notif.title,
                    body: notif.message,
                    url: targetUrl,
                    tag: tag
                });
            } else {
                try {
                    const browserNotif = new Notification(notif.title, { body: notif.message, tag: tag });
                    browserNotif.onclick = () => {
                        window.focus();
                        window.location.href = targetUrl;
                    };
                } catch {}
            }
        }
    }

    async function pollDueReminders() {
        try {
            const resp = await fetch("/api/notifications/poll", { credentials: "same-origin" });
            if (!resp.ok) return;
            const data = await resp.json();
            if (!data || !data.success) return;

            const badge = document.getElementById("notificationCountBadge");
            if (badge) {
                const count = Number(data.unread_count || 0);
                badge.textContent = count > 9 ? "9+" : String(count);
                badge.style.display = count > 0 ? "flex" : "none";
            }

            const seen = getSeenSet();
            const candidates = [...(data.triggered || []), ...(data.unread || [])];
            const handledInPass = new Set();
            candidates.forEach((n) => {
                if (!n || !n.id || handledInPass.has(n.id)) return;
                handledInPass.add(n.id);
                if (!seen.has(n.id)) {
                    markSeen(n.id);
                    dispatchBrowserOrInApp(n);
                }
            });
        } catch {}
    }

    // Check immediately after load, when tab regains focus, and every 10 seconds
    pollDueReminders();
    setInterval(pollDueReminders, 10000);
    document.addEventListener("visibilitychange", () => {
        if (document.visibilityState === "visible") pollDueReminders();
    });
}
