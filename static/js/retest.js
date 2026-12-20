document.querySelectorAll('.retest-btn').forEach(button => {
    button.addEventListener('click', async () => {
        if (button.disabled) return;
        const error = button.parentElement.querySelector('.retest-error');
        const label = button.textContent;
        error.hidden = true;
        button.disabled = true;
        button.textContent = 'Starting retest...';
        try {
            const response = await fetch(`/api/tests/${button.dataset.sessionId}/retest`, {
                method: 'POST', credentials: 'same-origin'
            });
            if (response.status === 401) {
                window.location.assign('/login');
                return;
            }
            const data = await response.json();
            if (!response.ok) throw new Error(data.detail || 'Could not start the retest.');
            window.location.assign(`/test/${data.session_id}`);
        } catch (err) {
            error.textContent = err.message || 'Could not reach the server. Please try again.';
            error.hidden = false;
            button.disabled = false;
            button.textContent = label;
        }
    });
});
