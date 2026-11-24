// Travel Mate — client-side helpers (kept small on purpose)
document.addEventListener('DOMContentLoaded', function () {
    // 1. Navbar gets a soft shadow once the page scrolls
    const nav = document.getElementById('mainNav');
    if (nav) {
        const onScroll = () => nav.classList.toggle('shadow-sm', window.scrollY > 10);
        window.addEventListener('scroll', onScroll, { passive: true });
        onScroll();
    }

    // 2. Password show/hide buttons on the login and register forms
    document.querySelectorAll('.toggle-pwd').forEach(btn => {
        btn.addEventListener('click', function () {
            const input = document.getElementById(this.getAttribute('data-target'));
            const icon = this.querySelector('i');
            if (!input) return;
            const show = input.type === 'password';
            input.type = show ? 'text' : 'password';
            if (icon) {
                icon.classList.toggle('bi-eye', !show);
                icon.classList.toggle('bi-eye-slash', show);
            }
        });
    });

    // 3. Date pickers: check-out can never be on or before check-in
    document.querySelectorAll('[data-checkin]').forEach(checkIn => {
        const form = checkIn.closest('form');
        const checkOut = form ? form.querySelector('[data-checkout]') : null;
        if (!checkOut) return;
        const sync = () => {
            if (!checkIn.value) return;
            const next = new Date(checkIn.value + 'T00:00:00');
            next.setDate(next.getDate() + 1);
            const min = next.toISOString().slice(0, 10);
            checkOut.min = min;
            if (checkOut.value && checkOut.value < min) checkOut.value = '';
        };
        checkIn.addEventListener('change', sync);
        sync();
    });

    // 4. Selects marked data-autosubmit re-run the form straight away
    document.querySelectorAll('select[data-autosubmit]').forEach(sel => {
        sel.addEventListener('change', () => sel.form && sel.form.submit());
    });

    // 7. Trip form: the return date can't be before the departure date
    document.querySelectorAll('[data-dep]').forEach(dep => {
        const form = dep.closest('form');
        const ret = form ? form.querySelector('[data-ret]') : null;
        if (!ret) return;
        const sync = () => {
            if (!dep.value) return;
            ret.min = dep.value;
            if (ret.value && ret.value < dep.value) ret.value = '';
        };
        dep.addEventListener('change', sync);
        sync();
    });

    // 8. Forms marked data-confirm ask before they submit (cancel trip, delete trip / expense)
    document.querySelectorAll('form[data-confirm]').forEach(form => {
        form.addEventListener('submit', event => {
            if (!window.confirm(form.dataset.confirm)) event.preventDefault();
        });
    });

    // 9. Spending doughnut charts (Chart.js is only loaded on pages that have one)
    const colours = { Accommodation: '#0284c7', Transport: '#6366f1', Food: '#f59e0b', Activities: '#10b981', Shopping: '#ec4899', Other: '#94a3b8' };
    document.querySelectorAll('canvas[data-doughnut]').forEach(canvas => {
        if (!window.Chart) return;
        const data = JSON.parse(canvas.dataset.doughnut);
        new Chart(canvas, {
            type: 'doughnut',
            data: { labels: data.labels, datasets: [{ data: data.values, backgroundColor: data.labels.map(l => colours[l] || '#94a3b8'), borderWidth: 2 }] },
            options: { maintainAspectRatio: false, cutout: '62%', plugins: { legend: { position: 'bottom', labels: { boxWidth: 12 } } } }
        });
    });

    // 10. Compare: tick 2-3 options of one list, then the Compare button opens the side-by-side page
    document.querySelectorAll('form.compare-form').forEach(form => {
        const boxes = Array.from(form.querySelectorAll('.compare-check'));
        const button = form.querySelector('[data-compare-submit]');
        const hint = form.querySelector('[data-compare-hint]');
        const MAX = 3;
        const update = () => {
            const picked = boxes.filter(b => b.checked).length;
            boxes.forEach(b => { b.disabled = !b.checked && picked >= MAX; });
            if (button) {
                button.disabled = picked < 2;
                button.textContent = picked >= 2 ? 'Compare ' + picked : 'Compare';
                button.classList.toggle('btn-primary', picked >= 2);
                button.classList.toggle('btn-outline-primary', picked < 2);
            }
            if (hint && picked >= MAX) hint.textContent = 'You can compare up to 3 at a time.';
        };
        boxes.forEach(b => b.addEventListener('change', update));
        update();
    });

    // 11. Booking form: live total and what it does to the trip budget (the server recalculates on submit)
    const bookingForm = document.querySelector('[data-booking-form]');
    if (bookingForm) {
        const price = parseFloat(bookingForm.dataset.price);
        const spent = parseFloat(bookingForm.dataset.spent);
        const budget = parseFloat(bookingForm.dataset.budget);
        const inputs = Array.from(bookingForm.querySelectorAll('[data-qty]'));
        const totalEl = document.getElementById('bookingTotal');
        const impactEl = document.getElementById('budgetImpact');
        const money = n => 'PKR\u00a0' + Math.round(n).toLocaleString('en-US');
        const refresh = () => {
            const qty = inputs.reduce((product, el) => product * (parseInt(el.value, 10) || 0), 1);
            const total = price * qty;
            totalEl.textContent = money(total);
            const pct = budget > 0 ? (spent + total) * 100 / budget : 0;
            if (!qty) { impactEl.textContent = ''; impactEl.className = 'small mt-2'; return; }
            if (pct >= 100) { impactEl.textContent = 'This takes you over your trip budget (' + Math.floor(pct) + '% used).'; impactEl.className = 'small mt-2 impact-exceeded'; }
            else if (pct >= 80) { impactEl.textContent = 'This takes you to ' + Math.floor(pct) + '% of your trip budget.'; impactEl.className = 'small mt-2 impact-warning'; }
            else { impactEl.textContent = 'You would be at ' + Math.floor(pct) + '% of your trip budget.'; impactEl.className = 'small mt-2 impact-ok'; }
        };
        inputs.forEach(el => el.addEventListener('input', refresh));
        refresh();
    }

    // 5. Search needs a destination: show the browser's own message if it's empty
    document.querySelectorAll('form.search-bar').forEach(form => {
        form.addEventListener('submit', event => {
            const dest = form.querySelector('select[name="destination"]');
            if (dest && !dest.value) {
                event.preventDefault();
                dest.focus();
                dest.reportValidity();
            }
        });
    });
});

// 6. Any image that fails to load falls back to a local placeholder
document.addEventListener('error', function (event) {
    const img = event.target;
    if (img && img.tagName === 'IMG' && !img.dataset.fallback) {
        img.dataset.fallback = '1';
        img.src = document.body.dataset.placeholder;
    }
}, true);
