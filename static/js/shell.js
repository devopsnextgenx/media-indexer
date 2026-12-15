import { initializeMediaIndexer } from "./shared/app.js";

const tabPartials = new Map([
    ["library", "/static/tabs/library.html"],
    ["explorer", "/static/tabs/explorer.html"],
    ["duplicates", "/static/tabs/duplicates.html"],
    ["downloads", "/static/tabs/downloads.html"],
]);

async function loadTabPartials() {
    await Promise.all([...tabPartials].map(async ([tab, url]) => {
        const panel = document.querySelector(`[data-tab="${tab}"]`);
        if (!panel) throw new Error(`Missing tab panel: ${tab}`);

        const response = await fetch(url);
        if (!response.ok) throw new Error(`Failed to load ${url}: HTTP ${response.status}`);
        panel.innerHTML = await response.text();
    }));
}

try {
    await loadTabPartials();
    initializeMediaIndexer();
} catch (error) {
    console.error("Media Indexer UI failed to initialize:", error);
    const message = document.createElement("p");
    message.className = "ui-load-error";
    message.setAttribute("role", "alert");
    message.textContent = `The interface could not be loaded: ${error.message}`;
    document.querySelector("main")?.prepend(message);
}
