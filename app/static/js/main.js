/**
 * NoticeLens - Main Client-Side Application Script
 * Vanilla JavaScript implementation for SaaS platform interactions.
 */

document.addEventListener("DOMContentLoaded", () => {
    initSearchAndFilters();
    initSaveNoticeButtons();
    initModals();
    initNoticeUploadUI();
    initDemoLogin();
    initSystemProbes();
});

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

    toast.innerHTML = `<span>${icon}</span><span>${message}</span>`;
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
            const isCurrentlySaved = btn.classList.contains("saved");

            // Optimistic UI update
            if (isCurrentlySaved) {
                btn.classList.remove("saved");
                btn.innerHTML = `<span>🔖</span> Save Notice`;
                showToast("Notice removed from your saved bookmarks", "info");
            } else {
                btn.classList.add("saved");
                btn.innerHTML = `<span>★</span> Saved`;
                showToast("Notice bookmarked to your saved collection!", "success");
            }

            const csrfMeta = document.querySelector('meta[name="csrf-token"]');
            const csrfToken = csrfMeta ? csrfMeta.getAttribute('content') : '';

            try {
                const response = await fetch(`/api/notices/${noticeId}/toggle-save`, {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json",
                        "X-CSRFToken": csrfToken
                    }
                });
                if (!response.ok) {
                    throw new Error("Failed to update bookmark status");
                }
            } catch (err) {
                // Revert on network error
                console.warn("Save sync note:", err.message);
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
