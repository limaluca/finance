(function () {
    var tabs = Array.prototype.slice.call(document.querySelectorAll('.m-tab'));
    var panels = Array.prototype.slice.call(document.querySelectorAll('.m-panel'));

    function showTab(name, options) {
        var known = panels.some(function (panel) { return panel.dataset.panel === name; });
        if (!known) name = 'resumo';
        panels.forEach(function (panel) {
            panel.hidden = panel.dataset.panel !== name;
        });
        tabs.forEach(function (tab) {
            var active = tab.dataset.tab === name;
            tab.classList.toggle('active', active);
            if (active) tab.setAttribute('aria-current', 'page');
            else tab.removeAttribute('aria-current');
        });
        document.documentElement.dataset.tab = name;
        if (options && options.scroll) window.scrollTo(0, 0);
    }

    tabs.forEach(function (tab) {
        tab.addEventListener('click', function (event) {
            if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
            event.preventDefault();
            var name = tab.dataset.tab;
            try {
                history.pushState({ tab: name }, '', '#' + name);
            } catch (error) {
                location.hash = name;
            }
            showTab(name, { scroll: true });
        });
    });

    window.addEventListener('popstate', function () {
        showTab((location.hash || '#resumo').slice(1), { scroll: true });
    });

    showTab((location.hash || '#resumo').slice(1), { scroll: false });

    function updateOnline() {
        var banner = document.getElementById('offline-banner');
        if (banner) banner.hidden = navigator.onLine;
    }
    window.addEventListener('online', updateOnline);
    window.addEventListener('offline', updateOnline);
    updateOnline();

    var search = document.getElementById('tx-search');
    var chips = Array.prototype.slice.call(document.querySelectorAll('.m-chip'));
    var rows = Array.prototype.slice.call(document.querySelectorAll('.m-tx'));
    var empty = document.getElementById('tx-empty');
    var activeCategory = '';

    function normalize(value) {
        return String(value || '').normalize('NFD')
            .replace(/[\u0300-\u036f]/g, '').toLowerCase().trim();
    }

    function applyFilters() {
        if (!rows.length) return;
        var query = normalize(search ? search.value : '');
        var shown = 0;
        rows.forEach(function (row) {
            var categoryOk = !activeCategory || row.dataset.category === activeCategory;
            var queryOk = !query || normalize(row.dataset.search || '').indexOf(query) >= 0;
            var visible = categoryOk && queryOk;
            row.hidden = !visible;
            if (visible) shown += 1;
        });
        if (empty) empty.hidden = shown > 0;
    }

    if (search) search.addEventListener('input', applyFilters);
    chips.forEach(function (chip) {
        chip.addEventListener('click', function () {
            activeCategory = chip.dataset.category || '';
            chips.forEach(function (other) {
                var active = other === chip;
                other.classList.toggle('active', active);
                other.setAttribute('aria-pressed', active ? 'true' : 'false');
            });
            applyFilters();
        });
    });

    var logout = document.getElementById('logout-form');
    if (logout) {
        logout.addEventListener('submit', function (event) {
            if (!('caches' in window)) return;
            event.preventDefault();
            caches.keys().then(function (keys) {
                return Promise.all(keys.map(function (key) { return caches.delete(key); }));
            }).catch(function () {}).then(function () { logout.submit(); });
        });
    }

    if ('serviceWorker' in navigator && location.protocol === 'https:') {
        window.addEventListener('load', function () {
            navigator.serviceWorker.register('/sw.js').catch(function () {});
        });
    }
}());
