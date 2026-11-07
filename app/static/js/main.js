/**
 * NoticeLens - Frontend Verification Script
 * Vanilla JavaScript implementation for testing frontend-backend communication.
 */

document.addEventListener("DOMContentLoaded", () => {
    const pingBtn = document.getElementById("pingBtn");
    const systemInfoBtn = document.getElementById("systemInfoBtn");
    const clearConsoleBtn = document.getElementById("clearConsoleBtn");
    const consoleOutput = document.getElementById("consoleOutput");
    const statusDot = document.getElementById("statusDot");
    const statusText = document.getElementById("statusText");
    const latencyDisplay = document.getElementById("latencyDisplay");

    /**
     * Update the visual status badge.
     * @param {'idle' | 'loading' | 'online' | 'error'} state 
     * @param {string} text 
     */
    function setStatus(state, text) {
        statusDot.className = "status-dot " + state;
        statusText.textContent = text;
    }

    /**
     * Log messages/objects to the on-screen console container.
     * @param {string} title 
     * @param {any} data 
     */
    function logToConsole(title, data) {
        const timestamp = new Date().toLocaleTimeString();
        const formatted = typeof data === "object" ? JSON.stringify(data, null, 2) : data;
        consoleOutput.textContent = `[${timestamp}] ${title}\n` + formatted;
    }

    /**
     * Execute a request to a backend endpoint and measure roundtrip latency.
     * @param {string} endpoint 
     * @param {string} label 
     */
    async function testEndpoint(endpoint, label) {
        setStatus("loading", "Connecting...");
        latencyDisplay.textContent = "Latency: measuring...";

        const startTime = performance.now();

        try {
            const response = await fetch(endpoint, {
                method: "GET",
                headers: {
                    "Accept": "application/json"
                }
            });

            const endTime = performance.now();
            const latencyMs = Math.round(endTime - startTime);
            latencyDisplay.textContent = `Latency: ${latencyMs} ms`;

            if (!response.ok) {
                throw new Error(`HTTP Error: ${response.status} ${response.statusText}`);
            }

            const data = await response.json();
            setStatus("online", "Connected (200 OK)");
            logToConsole(`SUCCESS: ${label} (${endpoint})`, data);
        } catch (error) {
            setStatus("error", "Connection Failed");
            latencyDisplay.textContent = "Latency: -- ms";
            logToConsole(`ERROR: ${label} (${endpoint})`, {
                message: error.message,
                hint: "Ensure Flask server is running on the expected host/port."
            });
        }
    }

    // Attach event listeners
    if (pingBtn) {
        pingBtn.addEventListener("click", () => {
            testEndpoint("/api/health", "Health Check Probe");
        });
    }

    if (systemInfoBtn) {
        systemInfoBtn.addEventListener("click", () => {
            testEndpoint("/api/status", "Runtime Status Probe");
        });
    }

    if (clearConsoleBtn) {
        clearConsoleBtn.addEventListener("click", () => {
            consoleOutput.textContent = "// Console cleared. Click 'Ping Flask API' to initiate new test.";
            setStatus("", "Awaiting Test");
            latencyDisplay.textContent = "Latency: -- ms";
        });
    }

    // Optional: automatic initial ping after DOM load to verify immediate communication
    setTimeout(() => {
        testEndpoint("/api/health", "Initial Frontend-Backend Handshake");
    }, 400);
});
