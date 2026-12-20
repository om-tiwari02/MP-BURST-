document.querySelectorAll('[data-retry-after]').forEach(button => {
    const label = button.textContent.trim();
    const until = Date.now() + Number(button.dataset.retryAfter) * 1000;
    function update() {
        const seconds = Math.max(0, Math.ceil((until - Date.now()) / 1000));
        button.disabled = seconds > 0;
        button.textContent = seconds ? `${label} (${seconds}s)` : label;
        if (seconds) setTimeout(update, 250);
    }
    update();
});
document.querySelectorAll('.auth-container form').forEach(form => {
    form.addEventListener('submit', () => {
        const button = form.querySelector('button[type="submit"]');
        if (button) {
            button.disabled = true;
            button.textContent = 'Please wait…';
        }
    });
});
