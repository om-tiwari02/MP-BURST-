document.addEventListener('DOMContentLoaded', () => {
    const modal = document.getElementById('chat-modal');
    const closeBtn = document.getElementById('close-chat');
    const chatForm = document.getElementById('chat-form');
    const chatInput = document.getElementById('chat-input');
    const chatMessages = document.getElementById('chat-messages');
    const qidInput = document.getElementById('chat-qid');
    
    // Open chat for specific question
    document.querySelectorAll('.open-chat-btn').forEach(btn => {
        btn.addEventListener('click', () => {
            const qid = btn.getAttribute('data-qid');
            qidInput.value = qid;
            
            // Clear previous chat
            chatMessages.innerHTML = '';
            
            // Add greeting
            addMessage('Hi! I am your AI Tutor. Ask me any doubt about this specific question.', 'ai');
            
            modal.classList.remove('hidden');
        });
    });
    
    // Close chat
    closeBtn.addEventListener('click', () => {
        modal.classList.add('hidden');
    });
    
    // Handle form submit
    chatForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        
        const text = chatInput.value.trim();
        if (!text || chatInput.disabled) return;
        
        const qid = qidInput.value;
        
        const history = chatMessages.innerText.slice(-3000);
        addMessage(text, 'user');
        chatInput.value = '';
        
        // Disable input while waiting
        chatInput.disabled = true;
        
        try {
            const response = await fetch('/api/chat', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    question_id: parseInt(qid),
                    session_id: Number(modal.dataset.session),
                    history,
                    message: text
                })
            });
            
            const data = await response.json();
            if (qid !== qidInput.value) return;
            if (response.ok) {
                addMessage(data.reply, 'ai');
            } else {
                const detail = typeof data.detail === 'string'
                    ? data.detail : 'Please enter a question doubt of up to 2,000 characters.';
                addMessage(detail, 'ai');
            }
        } catch (err) {
            if (qid === qidInput.value) {
                addMessage('Could not connect to the tutor. Please try again.', 'ai');
            }
        } finally {
            chatInput.disabled = false;
            chatInput.focus();
        }
    });
    
    function addMessage(text, sender) {
        const div = document.createElement('div');
        div.className = `msg msg-${sender}`;
        div.textContent = text;
        chatMessages.appendChild(div);
        chatMessages.scrollTop = chatMessages.scrollHeight;
    }
});
