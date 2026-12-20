// Scheduling runs on the server. This only opens a running exam in a visible tab.
(() => {
    if (/^\/(test\/|login|register|forgot-password|logout)/.test(location.pathname)) return;
    let busy = false;
    let stopped = false;
    async function check() {
        if (busy || stopped || document.hidden) return;
        busy = true;
        try {
            const response = await fetch('/api/planner/active', {cache: 'no-store'});
            if (response.status === 401) { stopped = true; return; }
            if (!response.ok) return;
            const data = await response.json();
            if (data.session_id) location.assign('/test/' + data.session_id);
        } catch (_) { /* Retry after temporary network failures. */ }
        finally { busy = false; }
    }
    setInterval(check, 5000);
    document.addEventListener('visibilitychange', check);
    check();
})();
