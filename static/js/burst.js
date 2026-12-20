(() => {
    'use strict';
    const themes = ['violet', 'ocean', 'berry'];
    const themeButton = document.getElementById('palette-toggle');
    function setTheme(theme) {
        document.body.dataset.palette = themes.includes(theme) ? theme : 'violet';
        if (themeButton) themeButton.setAttribute('aria-label', `Colour theme: ${document.body.dataset.palette}. Switch to the next theme`);
    }
    try { setTheme(localStorage.getItem('mpburst-palette')); } catch { setTheme('violet'); }
    themeButton?.addEventListener('click', () => {
        const next = themes[(themes.indexOf(document.body.dataset.palette) + 1) % themes.length];
        setTheme(next);
        try { localStorage.setItem('mpburst-palette', next); } catch { /* Storage is optional. */ }
    });
    document.querySelectorAll('.nav-links a').forEach(a => {
        if (a.pathname === location.pathname) a.setAttribute('aria-current', 'page');
    });
    document.getElementById('main-content')?.classList.add('page-enter');
    const modeSelect = document.getElementById('test_type');
    const modeButtons = document.querySelectorAll('[data-test-mode]');
    function reflectMode() { modeButtons.forEach(b => b.setAttribute('aria-pressed', String(b.dataset.testMode === modeSelect?.value))); }
    modeButtons.forEach(b => b.addEventListener('click', () => {
        modeSelect.value = b.dataset.testMode;
        modeSelect.dispatchEvent(new Event('change', { bubbles: true }));
    }));
    modeSelect?.addEventListener('change', reflectMode);
    reflectMode();

    document.querySelectorAll('input[type="password"]').forEach(input => {
        const wrap = document.createElement('div'); wrap.className = 'password-wrap';
        input.before(wrap); wrap.append(input);
        const button = document.createElement('button'); button.type = 'button'; button.className = 'password-toggle';
        button.textContent = 'Show'; button.setAttribute('aria-label', 'Show password'); button.setAttribute('aria-pressed', 'false');
        button.onclick = () => {
            const visible = input.type === 'password'; input.type = visible ? 'text' : 'password';
            button.textContent = visible ? 'Hide' : 'Show'; button.setAttribute('aria-label', visible ? 'Hide password' : 'Show password'); button.setAttribute('aria-pressed', String(visible));
        };
        wrap.append(button);
    });

    const testForm = document.getElementById('test-form');
    if (testForm) {
        const cards = [...testForm.querySelectorAll('.question-card')];
        const nav = document.createElement('nav'); nav.className = 'question-jump'; nav.setAttribute('aria-label', 'Jump to a question');
        const status = document.createElement('div'); status.className = 'answer-progress';
        const bar = document.createElement('progress'); bar.max = cards.length; bar.setAttribute('aria-label', 'Questions answered');
        const label = document.createElement('span'); status.append(bar, label);
        document.querySelector('.test-header').append(status);
        const languages = document.createElement('div'); languages.className = 'language-switch'; languages.setAttribute('role', 'group'); languages.setAttribute('aria-label', 'Question language');
        for (const [value, text] of [['both', 'English + Hindi'], ['en', 'English'], ['hi', 'Hindi']]) {
            const b = document.createElement('button'); b.type = 'button'; b.textContent = text; b.setAttribute('aria-pressed', String(value === 'both'));
            b.onclick = () => { document.querySelector('.test-container').dataset.language = value; languages.querySelectorAll('button').forEach(button => button.setAttribute('aria-pressed', String(button === b))); };
            languages.append(b);
        }
        cards.forEach((card, index) => { card.id = `test-question-${index + 1}`; const a = document.createElement('a'); a.href = `#${card.id}`; a.textContent = index + 1; nav.append(a); });
        testForm.before(languages, nav);
        function updateAnswers() {
            let answered = 0;
            cards.forEach((card, index) => {
                const done = !!card.querySelector('input:checked'); answered += Number(done);
                nav.children[index].classList.toggle('answered', done);
                nav.children[index].setAttribute('aria-label', `Question ${index + 1}, ${done ? 'answered' : 'unanswered'}`);
            });
            bar.value = answered; label.textContent = `${answered} of ${cards.length} answered`;
        }
        testForm.addEventListener('change', updateAnswers); updateAnswers();
    }

    const reviews = [...document.querySelectorAll('.review-card')];
    if (reviews.length) {
        const filters = document.createElement('div'); filters.className = 'review-filters'; filters.setAttribute('role', 'group'); filters.setAttribute('aria-label', 'Filter test results');
        const resultCount = document.createElement('p'); resultCount.setAttribute('role', 'status');
        const items = [['all', 'All'], ['correct', 'Correct'], ['incorrect', 'Incorrect'], ['unattempted', 'Skipped'], ['pending', 'Excluded']];
        items.forEach(([value, text]) => {
            const count = reviews.filter(c => value === 'all' || c.classList.contains(value)).length;
            if (!count && value !== 'all') return;
            const b = document.createElement('button'); b.type = 'button'; b.textContent = `${text} (${count})`; b.setAttribute('aria-pressed', String(value === 'all'));
            b.onclick = () => {
                reviews.forEach(c => c.hidden = value !== 'all' && !c.classList.contains(value));
                filters.querySelectorAll('button').forEach(button => button.setAttribute('aria-pressed', String(button === b)));
                resultCount.textContent = `Showing ${count} questions`;
            };
            filters.append(b);
        });
        document.querySelector('.review-header').after(filters, resultCount);
    }
})();
