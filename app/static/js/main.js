// main.js – навигация, переключение языка, выбор путей
document.addEventListener('DOMContentLoaded', () => {
    // --- Сворачивание меню ---
    const sidebar = document.getElementById('sidebar');
    const toggleBtn = document.getElementById('toggleSidebarBtn');
    const content = document.getElementById('content');
    toggleBtn.addEventListener('click', () => {
        sidebar.classList.toggle('collapsed');
        content.classList.toggle('expanded');
    });

    // --- Переключение страниц ---
    const menuItems = document.querySelectorAll('.menu-item');
    const pages = {
        compress: document.getElementById('page-compress'),
        build: document.getElementById('page-build'),
        preview: document.getElementById('page-preview'),
        settings: document.getElementById('page-settings'),
        about: document.getElementById('page-about')
    };

    function switchPage(pageId) {
        Object.values(pages).forEach(p => p.classList.remove('active'));
        if (pages[pageId]) pages[pageId].classList.add('active');
        menuItems.forEach(item => {
            item.classList.toggle('active', item.dataset.page === pageId);
        });
    }

    menuItems.forEach(item => {
        item.addEventListener('click', () => {
            switchPage(item.dataset.page);
            if (item.dataset.page === 'settings') checkBuildTools();
        });
    });

    if (document.getElementById('page-settings')?.classList.contains('active')) checkBuildTools();

    // Активируем пункт меню для начальной страницы
    const activePage = document.querySelector('.page.active');
    if (activePage) {
        menuItems.forEach(item => {
            if (item.dataset.page === activePage.id.replace('page-', '')) {
                item.classList.add('active');
            }
        });
    }

    // --- Переключатель языков ---
    const langSelects = document.querySelectorAll('#langSelect, #settingsLangSelect');
    if (langSelects.length > 0) {
        const savedLang = localStorage.getItem('app:language') || 'ru';
        langSelects.forEach(sel => { sel.value = savedLang; });

        langSelects.forEach(langSelect => {
            langSelect.addEventListener('change', async function () {
                const lang = this.value;
                if (window.i18n) {
                    const success = await window.i18n.switchLanguage(lang);
                    if (success) {
                        langSelects.forEach(sel => { sel.value = lang; });
                    }
                }
            });
        });
    }

    // --- Выбор путей в настройках ---
    const pathSelectors = [
        { btnId: 'selectEngineSrcBtn', inputId: 'engineSrcPath', type: 'folder' },
        { btnId: 'selectEmsdkBtn', inputId: 'emsdkPath', type: 'folder' },
        { btnId: 'selectWasmOptBtn', inputId: 'wasmOptPath', type: 'file', filter: 'exe' },
        { btnId: 'selectCustomScriptBtn', inputId: 'customBuildScript', type: 'folder' },
        { btnId: 'selectGdbuildBtn', inputId: 'gdbuildProfilesPath', type: 'folder' },
    ];


    // Build-tools checks are deliberately initialized only after the page becomes interactive.
    let toolsCheckRunning = false;
    let toolsCheckedOnce = false;
    const refreshToolsBtn = document.getElementById('refreshBuildToolsBtn');
    const statusRoot = document.getElementById('buildToolsStatus');

    async function copyDependencyHint(state) {
        const hint = state?.dataset.tooltip;
        if (!hint) return;
        try {
            await navigator.clipboard.writeText(hint);
        } catch (_) {
            const field = document.createElement('textarea');
            field.value = hint;
            field.setAttribute('readonly', '');
            field.style.position = 'fixed';
            field.style.opacity = '0';
            document.body.appendChild(field);
            field.select();
            document.execCommand('copy');
            field.remove();
        }
        state.dataset.copied = 'true';
        state.title = 'Подсказка скопирована';
        window.setTimeout(() => {
            delete state.dataset.copied;
            state.title = 'Нажмите, чтобы скопировать подсказку';
        }, 1400);
    }

    if (statusRoot) {
        statusRoot.addEventListener('click', (event) => {
            const state = event.target.closest('.dependency-state');
            if (state) copyDependencyHint(state);
        });
        statusRoot.addEventListener('keydown', (event) => {
            const state = event.target.closest('.dependency-state');
            if (state && (event.key === 'Enter' || event.key === ' ')) {
                event.preventDefault();
                copyDependencyHint(state);
            }
        });
    }

    async function checkBuildTools(force = false) {
        const statusRoot = document.getElementById('buildToolsStatus');
        if (!statusRoot || toolsCheckRunning || (toolsCheckedOnce && !force)) return;
        toolsCheckRunning = true;
        if (refreshToolsBtn) {
            refreshToolsBtn.disabled = true;
            refreshToolsBtn.classList.add('is-loading');
        }
        statusRoot.querySelectorAll('.dependency-state').forEach(state => {
            state.textContent = 'Проверка…';
            state.dataset.state = 'checking';
            state.dataset.tooltip = 'Выполняется проверка компонента…';
            state.setAttribute('aria-label', 'Выполняется проверка компонента');
        });
        const payload = {
            source_path: document.getElementById('engineSrcPath')?.value || '',
            emsdk_path: document.getElementById('emsdkPath')?.value || '',
            wasm_opt_path: document.getElementById('wasmOptPath')?.value || ''
        };
        try {
            const response = await fetch('/api/check-build-tools', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            });
            if (!response.ok) throw new Error('HTTP ' + response.status);
            const data = await response.json();
            const tools = data.tools || {};
            const labels = { python: 'Python', scons: 'SCons', godot: 'Godot', emsdk: 'Emscripten', wasm_opt: 'wasm-opt' };
            Object.entries(tools).forEach(([key, item]) => {
                const row = statusRoot.querySelector('[data-tool="' + key + '"]');
                if (!row) return;
                const state = row.querySelector('.dependency-state');
                const detail = row.querySelector('.dependency-detail');
                const sconsDiagnostic = key === 'python'
                    ? [item.version, item.error, tools.scons?.version, tools.scons?.error]
                        .filter(Boolean).join(' ').toLowerCase()
                    : '';
                const sconsMissing = key === 'python' && (
                    sconsDiagnostic.includes('no module named scons') ||
                    sconsDiagnostic.includes("no module named 'scons'") ||
                    sconsDiagnostic.includes('modulenotfounderror')
                );
                const ready = key === 'python'
                    ? Boolean(item.ok && tools.scons && tools.scons.ok && !sconsMissing)
                    : Boolean(item.ok);
                const sconsError = key === 'python' && tools.scons && !tools.scons.ok
                    ? (tools.scons.error || item.error || 'SCons is unavailable')
                    : '';
                const diagnostic = sconsError || item.error || '';
                const tooltipText = ready
                    ? [item.version, item.path].filter(Boolean).join(' · ') || (labels[key] || key) + ': ready'
                    : diagnostic || (labels[key] || key) + ': check failed; verify the selected path and installation';
                if (state) {
                    state.textContent = ready ? 'Готово' : 'Не найдено';
                    state.dataset.state = ready ? 'ready' : 'missing';
                    state.dataset.tooltip = tooltipText;
                    state.setAttribute('aria-label', tooltipText);
                    state.setAttribute('tabindex', '0');
                    state.title = 'Нажмите, чтобы скопировать подсказку';
                }
                if (detail) {
                    const value = [item.version, item.path].filter(Boolean).join(' · ');
                    detail.textContent = value || (labels[key] || key);
                }
            });
            toolsCheckedOnce = true;
            const error = document.getElementById('buildToolsError');
            if (error) { error.hidden = true; error.textContent = ''; }
        } catch (error) {
            const box = document.getElementById('buildToolsError');
            if (box) { box.hidden = false; box.textContent = 'Не удалось проверить инструменты: ' + error.message; }
        } finally {
            toolsCheckRunning = false;
            if (refreshToolsBtn) {
                refreshToolsBtn.disabled = false;
                refreshToolsBtn.classList.remove('is-loading');
            }
        }
    }

    if (refreshToolsBtn) refreshToolsBtn.addEventListener('click', () => checkBuildTools(true));

    pathSelectors.forEach(({ btnId, inputId, type, filter }) => {
        const btn = document.getElementById(btnId);
        const input = document.getElementById(inputId);
        if (!btn || !input) return;

        btn.addEventListener('click', async () => {
            try {
                let endpoint = type === 'file' ? '/api/select-file' : '/api/select-folder';
                if (filter) endpoint += `?filter=${filter}`;
                const response = await fetch(endpoint);
                const data = await response.json();
                if (data.path) {
                    input.value = data.path;
                    input.dispatchEvent(new Event('input', { bubbles: true }));
                }
            } catch (e) {
                console.error('Ошибка выбора пути:', e);
            }
        });
    });
});