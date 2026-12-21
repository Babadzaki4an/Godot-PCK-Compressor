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

    let toolsCheckRunning = false;\n    let toolsCheckedOnce = false;\n\n    function switchPage(pageId) {
        Object.values(pages).forEach(p => p.classList.remove('active'));
        if (pages[pageId]) pages[pageId].classList.add('active');
        menuItems.forEach(item => {
            item.classList.toggle('active', item.dataset.page === pageId);
        });
        if (pageId === 'settings') checkBuildTools();
    }

    menuItems.forEach(item => {
        item.addEventListener('click', () => switchPage(item.dataset.page));
    });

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

    const refreshToolsBtn = document.getElementById('refreshBuildToolsBtn');
    const toolsContainer = document.getElementById('buildToolsStatus');
    const toolsError = document.getElementById('buildToolsError');
    const toolInputs = { godot: 'engineSrcPath', emsdk: 'emsdkPath', wasm_opt: 'wasmOptPath' };

    function toolText(key) {
        return window.i18n ? window.i18n.t(key) : key;
    }

    function renderToolRow(name, data) {
        const row = toolsContainer?.querySelector('[data-tool="' + name + '"]');
        if (!row) return;
        const state = row.querySelector('.dependency-state');
        const detail = row.querySelector('.dependency-detail');
        const actions = row.querySelector('.dependency-actions');
        state.dataset.state = data.ok ? 'ready' : 'missing';
        state.textContent = data.ok ? toolText('settings_tools_ready') : toolText('settings_tools_missing');
        detail.textContent = [data.version, data.path, data.error].filter(Boolean).join(' · ');
        actions.replaceChildren();

        if (name === 'python' && !data.ok) {
            const install = document.createElement('button');
            install.className = 'button primary-button button-compact';
            install.textContent = toolText('settings_tools_install_scons');
            install.addEventListener('click', installScons);
            actions.appendChild(install);
        } else if (name !== 'python' && !data.ok) {
            const choose = document.createElement('button');
            choose.className = 'button second-button button-compact';
            choose.textContent = toolText('settings_tools_choose_folder');
            choose.addEventListener('click', () => chooseToolPath(name));
            actions.appendChild(choose);
            const link = document.createElement('a');
            link.className = 'dependency-download-link';
            link.target = '_blank';
            link.rel = 'noopener noreferrer';
            link.textContent = toolText('settings_tools_download');
            link.href = name === 'godot'
                ? 'https://github.com/godotengine/godot/releases'
                : name === 'emsdk'
                    ? 'https://emscripten.org/docs/getting_started/downloads.html'
                    : 'https://github.com/WebAssembly/binaryen/releases';
            actions.appendChild(link);
        }
    }

    async function checkBuildTools() {
        if (toolsCheckRunning || !toolsContainer) return;
        toolsCheckRunning = true;
        if (refreshToolsBtn) {
            refreshToolsBtn.disabled = true;
            refreshToolsBtn.classList.add('is-loading');
        }
        if (toolsError) toolsError.hidden = true;
        toolsContainer.querySelectorAll('.dependency-row').forEach(row => {
            const state = row.querySelector('.dependency-state');
            state.dataset.state = 'checking';
            state.textContent = toolText('settings_tools_checking');
        });
        try {
            const response = await fetch('/api/check-build-tools', {
                method: 'POST', headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({
                    source_path: document.getElementById('engineSrcPath')?.value || '',
                    emsdk_path: document.getElementById('emsdkPath')?.value || '',
                    wasm_opt_path: document.getElementById('wasmOptPath')?.value || ''
                })
            });
            const payload = await response.json();
            if (!response.ok || !payload.ok) throw new Error(payload.detail || 'Request failed');
            const tools = payload.tools;
            renderToolRow('python', {
                ok: tools.python.ok && tools.scons.ok,
                version: 'Python ' + tools.python.version + (tools.scons.ok ? ' · SCons ' + tools.scons.version : ''),
                path: tools.python.path,
                error: tools.scons.error
            });
            ['godot', 'emsdk', 'wasm_opt'].forEach(name => renderToolRow(name, tools[name]));
            toolsCheckedOnce = true;
        } catch (error) {
            if (toolsError) {
                toolsError.textContent = error.message || String(error);
                toolsError.hidden = false;
            }
        } finally {
            toolsCheckRunning = false;
            if (refreshToolsBtn) {
                refreshToolsBtn.disabled = false;
                refreshToolsBtn.classList.remove('is-loading');
            }
        }
    }

    async function chooseToolPath(name) {
        const input = document.getElementById(toolInputs[name]);
        const isFile = name === 'wasm_opt';
        const response = await fetch(isFile ? '/api/select-file?filter=exe' : '/api/select-folder');
        const data = await response.json();
        if (data.path && input) {
            input.value = data.path;
            input.dispatchEvent(new Event('input', {bubbles: true}));
            checkBuildTools();
        }
    }

    async function installScons() {
        const button = toolsContainer.querySelector('[data-tool="python"] button');
        if (button) button.disabled = true;
        try {
            const response = await fetch('/api/install-scons', {method: 'POST'});
            const data = await response.json();
            if (!response.ok || !data.ok) throw new Error(data.detail || 'SCons installation failed');
            await checkBuildTools();
        } catch (error) {
            if (toolsError) {
                toolsError.textContent = error.message || String(error);
                toolsError.hidden = false;
            }
        } finally {
            if (button) button.disabled = false;
        }
    }

    if (refreshToolsBtn) refreshToolsBtn.addEventListener('click', checkBuildTools);
    window.addEventListener('language-changed', () => {
        if (toolsCheckedOnce) checkBuildTools();
    });

    if (pages.settings?.classList.contains('active')) checkBuildTools();
});