// main.js – навигация, переключение языка, выбор путей
document.addEventListener('DOMContentLoaded', () => {
    let defaultPathsReady = Promise.resolve();
    let defaultBuildPaths = {};
    // --- Сворачивание меню ---
    const sidebar = document.getElementById('sidebar');
    const toggleBtn = document.getElementById('toggleSidebarBtn');
    const content = document.getElementById('content');
    toggleBtn.addEventListener('click', () => {
        sidebar.classList.toggle('collapsed');
        content.classList.toggle('expanded');
    });

    // Shared collapsible panels (same interaction and markup as Compression).
    document.querySelectorAll('[data-collapse-toggle]').forEach((button) => {
        const key = button.dataset.collapseToggle;
        const content = document.querySelector('[data-collapse-content="' + key + '"]');
        if (!key || !content) return;
        const storageKey = 'app:collapse:' + key;
        if (!content.id) content.id = key;
        const saved = localStorage.getItem(storageKey);
        const isOpen = saved === null ? content.classList.contains('open') : saved === 'open';
        content.classList.toggle('open', isOpen);
        button.classList.toggle('collapsed', !isOpen);
        button.setAttribute('aria-expanded', String(isOpen));
        const header = button.closest('.collapsible-header');
        const toggle = () => {
            const open = content.classList.toggle('open');
            button.classList.toggle('collapsed', !open);
            button.setAttribute('aria-expanded', String(open));
            localStorage.setItem(storageKey, open ? 'open' : 'closed');
        };
        if (header) {
            header.classList.add('is-clickable');
            header.setAttribute('role', 'button');
            header.setAttribute('tabindex', '0');
            header.setAttribute('aria-controls', content.id || key);
            header.setAttribute('aria-expanded', String(isOpen));
            header.addEventListener('click', (event) => {
                if (event.target.closest('button:not(.toggle-btn), input, select, a, label')) return;
                toggle();
                header.setAttribute('aria-expanded', String(content.classList.contains('open')));
            });
            header.addEventListener('keydown', (event) => {
                if (event.target !== header || !['Enter', ' '].includes(event.key)) return;
                event.preventDefault();
                toggle();
                header.setAttribute('aria-expanded', String(content.classList.contains('open')));
            });
        } else {
            button.addEventListener('click', toggle);
        }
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
            if (item.dataset.page === 'settings') {
                defaultPathsReady.then(() => {
                    checkBuildTools();
                    loadGodotVersions().then(() => refreshGodotSourceVersion(true));
                });
            }
        });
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
        { btnId: 'selectWasmOptBtn', inputId: 'wasmOptPath', type: 'folder' },
        { btnId: 'selectCustomScriptBtn', inputId: 'customBuildScript', type: 'folder' },
        { btnId: 'selectGdbuildBtn', inputId: 'gdbuildProfilesPath', type: 'folder' },
    ];

    // Fill only unset paths; explicit user selections always take precedence.
    defaultPathsReady = fetch('/api/default-build-paths')
        .then(response => {
            if (!response.ok) throw new Error('HTTP ' + response.status);
            return response.json();
        })
        .then(paths => {
            defaultBuildPaths = paths;
            Object.entries(paths).forEach(([id, path]) => {
                const input = document.getElementById(id);
                const storageKey = 'app:' + id;
                const savedPath = localStorage.getItem(storageKey);
                if (!input || input.value.trim() || (savedPath && savedPath.trim())) return;
                input.value = path;
                localStorage.setItem(storageKey, path);
            });
        })
        .catch(error => console.warn('Could not initialize default build folders:', error));

    document.querySelectorAll('[data-reset-default]').forEach((button) => {
        button.addEventListener('click', async () => {
            await defaultPathsReady;
            const inputId = button.dataset.resetDefault;
            const input = document.getElementById(inputId);
            const defaultPath = defaultBuildPaths[inputId];
            if (!input || !defaultPath) return;
            input.value = defaultPath;
            localStorage.setItem('app:' + inputId, defaultPath);
            input.dispatchEvent(new Event('input', { bubbles: true }));
            input.dispatchEvent(new Event('change', { bubbles: true }));
            window.dispatchEvent(new CustomEvent('build-path-reset', { detail: { inputId } }));
            if (['engineSrcPath', 'emsdkPath', 'wasmOptPath'].includes(inputId)) {
                toolsCheckedOnce = false;
                checkBuildTools(true);
            }
        });
    });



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
                const ready = Boolean(item.ok);
                const diagnostic = item.error || '';
                const tooltipText = ready
                    ? [item.version, item.path].filter(Boolean).join(' · ') || (labels[key] || key) + ': ready'
                    : diagnostic || (labels[key] || key) + ': check failed; verify the selected path and installation';
                if (state) {
                    state.textContent = ready ? 'Готово' : 'Не найдено';
                    state.dataset.state = ready ? 'ready' : 'missing';
                    state.dataset.tooltip = tooltipText;
                    state.setAttribute('aria-label', tooltipText);
                    state.setAttribute('tabindex', '0');
                }
                if (detail) {
                    const value = [item.version, item.path].filter(Boolean).join(' · ');
                    detail.textContent = value || (labels[key] || key);
                }
            });
            toolsCheckedOnce = true;
            await refreshGodotSourceVersion(true);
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

    ['engineSrcPath', 'emsdkPath', 'wasmOptPath'].forEach((id) => {
        const input = document.getElementById(id);
        input?.addEventListener('change', () => {
            toolsCheckedOnce = false;
            checkBuildTools(true);
        });
    });

    if (refreshToolsBtn) refreshToolsBtn.addEventListener('click', (event) => {
        event.preventDefault();
        event.stopPropagation();
        checkBuildTools(true);
    });


    // Detect the exact revision checked out in the selected source folder.
    const godotVersionSelect = document.getElementById('godotSourceVersion');
    const godotSourcePath = document.getElementById('engineSrcPath');
    const godotSourceCurrent = document.getElementById('godotSourceCurrent');
    async function refreshGodotSourceVersion(selectCurrent = false) {
        if (!godotSourcePath) return;
        const selectedPath = godotSourcePath.value.trim();
        try {
            // The Python endpoint owns diagnostics; this request is made even for an empty path.
            const response = await fetch('/api/godot-source-version?path=' + encodeURIComponent(selectedPath));
            const data = await response.json();
            if (!data.ok) {
                if (godotSourceCurrent) {
                    godotSourceCurrent.textContent = data.description ||
                        window.i18n?.t('settings_tools_current_version_unknown', 'In folder: not detected') ||
                        'In folder: not detected';
                }
                return;
            }
            if (godotSourceCurrent) godotSourceCurrent.textContent = data.tag || data.description || '—';
            if (selectCurrent && data.tag && godotVersionSelect) {
                let currentOption = Array.from(godotVersionSelect.options).find(option => option.value === data.tag);
                if (!currentOption) {
                    currentOption = document.createElement('option');
                    currentOption.value = data.tag;
                    currentOption.textContent = data.tag;
                    godotVersionSelect.add(currentOption, 0);
                }
                godotVersionSelect.value = data.tag;
            }
        } catch (_) {
            if (godotSourceCurrent) {
                godotSourceCurrent.textContent = window.i18n?.t('settings_tools_current_version_unknown', 'In folder: not detected') || 'In folder: not detected';
            }
        }
        finally {
            window.dispatchEvent(new Event('godot-source-version-updated'));
        }
    }
    godotSourcePath?.addEventListener('change', () => refreshGodotSourceVersion(true));
    godotSourcePath?.addEventListener('blur', () => refreshGodotSourceVersion(true));
    refreshGodotSourceVersion(false);
    let godotVersionsLoaded = false;
    async function loadGodotVersions() {
        if (!godotVersionSelect || godotVersionsLoaded) return;
        godotVersionsLoaded = true;
        try {
            const response = await fetch('/api/godot-versions');
            if (!response.ok) throw new Error('HTTP ' + response.status);
            const data = await response.json();
            const saved = godotVersionSelect.value || '';
            const versions = Array.isArray(data.versions) && data.versions.length
                ? data.versions
                : ['4.8-stable', '4.7-stable', '4.6-stable', '4.5-stable', '4.4-stable', '4.3-stable', '4.2-stable', '4.1-stable', '4.0-stable'];
            godotVersionSelect.replaceChildren();
            versions.forEach(version => {
                const option = document.createElement('option');
                option.value = version;
                option.textContent = version;
                godotVersionSelect.appendChild(option);
            });
            // The checked-out source tree is authoritative; never restore the
            // HTML default or a stale previous selection over its actual version.
            if (godotSourcePath?.value.trim()) {
                godotVersionSelect.value = '';
                await refreshGodotSourceVersion(true);
                if (!godotVersionSelect.value && godotSourceCurrent) {
                    godotSourceCurrent.textContent =
                        window.i18n?.t('settings_tools_current_version_unknown', 'In folder: not detected') ||
                        'In folder: not detected';
                }
            } else {
                godotVersionSelect.value = versions.includes(saved) ? saved : versions[0];
                await refreshGodotSourceVersion(false);
            }
        } catch (error) {
            godotVersionsLoaded = false;
            console.warn('Could not load Godot tags:', error);
        }
    }

    // Resolve the checked-out source version after default paths have loaded,
    // so the Build tab has the same detected version even if Settings was never opened.
    defaultPathsReady.then(async () => {
        await loadGodotVersions();
        await refreshGodotSourceVersion(true);
    });

    // Background installers: destinations are used only by tools that install into folders.
    const installProgress = document.getElementById('dependencyInstallProgress');
    const installMessage = document.getElementById('dependencyInstallMessage');
    const installFill = document.getElementById('dependencyProgressFill');
    let activeInstall = false;
    let activeInstallJobId = null;
    document.querySelectorAll('[data-install-tool]').forEach((button) => {
        button.addEventListener('click', async () => {
            if (activeInstall) return;
            const tool = button.dataset.installTool;
            const pathIds = { godot: 'engineSrcPath', emsdk: 'emsdkPath', wasm_opt: 'wasmOptPath' };
            const destinationInput = document.getElementById(pathIds[tool] || '');
            let destination = tool === 'scons' ? '' : (destinationInput?.value.trim() || '');
            if (tool !== 'scons' && !destination) {
                try {
                    const response = await fetch('/api/select-folder');
                    const selected = await response.json();
                    if (!selected.path) return;
                    destination = selected.path;
                    if (destinationInput) {
                        destinationInput.value = destination;
                        destinationInput.dispatchEvent(new Event('input', { bubbles: true }));
                    }
                } catch (error) {
                    showToast(String(error), 'error', 3000);
                    return;
                }
            }
            activeInstall = true;
            const buttons = Array.from(document.querySelectorAll('[data-install-tool]'));
            buttons.forEach((item) => { item.disabled = true; });
            if (installProgress) installProgress.hidden = false;
            const cancelInstallButton = document.getElementById('dependencyInstallCancel');
            if (cancelInstallButton) cancelInstallButton.disabled = false;
            const installPercent = document.getElementById('dependencyInstallPercent');
            const translateInstallMessage = (message) => {
                if (!message) return window.i18n?.t('install_preparing', 'Preparing installation') || 'Preparing installation';
                if (message.startsWith('install_downloading|')) {
                    const parts = message.split('|');
                    return (window.i18n?.t('install_downloading', 'Downloading') || 'Downloading') + ' ' + parts[1] + ' MB' + (parts[2] && parts[2] !== '?' ? ' / ' + parts[2] + ' MB' : '');
                }
                if (message.startsWith('install_godot_fetch|')) {
                    const percent = message.split('|')[1] || '0';
                    return (window.i18n?.t('install_godot_fetch', 'Receiving Godot source objects') || 'Receiving Godot source objects') + ' · ' + percent + '%';
                }
                if (message.startsWith('install_emsdk_step|')) {
                    const parts = message.split('|');
                    const stepLabels = {
                        update: window.i18n?.t('install_emsdk_update', 'Preparing SDK'),
                        install: window.i18n?.t('install_emsdk_install', 'Installing SDK components'),
                        activate: window.i18n?.t('install_emsdk_activate', 'Finalizing SDK')
                    };
                    return stepLabels[parts[1]] || window.i18n?.t('install_emsdk_title', 'Installing Emscripten');
                }
                return window.i18n?.t(message, message);
            };
            if (installMessage) {
                installMessage.textContent = translateInstallMessage('install_preparing');
                installMessage.title = '';
                installMessage.dataset.tooltip = '';
            }
            if (installPercent) installPercent.textContent = '0%';
            if (installFill) installFill.style.width = '0%';
            try {
                const response = await fetch('/api/install-tool', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ tool, destination, version: document.getElementById('godotSourceVersion')?.value || '4.8-stable' })
                });
                const job = await response.json();
                if (!response.ok) throw new Error(job.detail || 'Не удалось запустить установку');
                activeInstallJobId = job.id;
                let state = job;
                while (state.status === 'starting' || state.status === 'running') {
                    const emsdkLiveStep = typeof state.message === 'string' && state.message.startsWith('install_emsdk_step|');
                    const emsdkStepOutput = emsdkLiveStep ? state.message.split('|').slice(2).join('|') : '';
                    const hasReportedPercent = /(?<!\d)\d{1,3}%/.test(emsdkStepOutput);
                    const downloadParts = typeof state.message === 'string' && state.message.startsWith('install_downloading|')
                        ? state.message.split('|') : null;
                    if (installMessage) {
                        const translatedMessage = translateInstallMessage(state.message);
                        installMessage.textContent = translatedMessage;
                        installMessage.title = translatedMessage;
                        installMessage.dataset.tooltip = [translatedMessage, emsdkStepOutput].filter(Boolean).join(' · ');
                        installMessage.setAttribute('tabindex', '0');
                    }
                    if (installPercent) {
                        const reportedPercent = downloadParts?.[3];
                        installPercent.textContent = downloadParts?.[2] === '?'
                            ? downloadParts[1] + ' MB'
                            : (reportedPercent !== undefined
                                ? reportedPercent + '%' : (state.progress || 0) + '%');
                    }
                    const progressTrack = installFill?.parentElement;
                    const downloadWithoutSize = Boolean(downloadParts && downloadParts[2] === '?');
                    if (progressTrack) progressTrack.classList.toggle('is-indeterminate',
                        (emsdkLiveStep && !hasReportedPercent) || downloadWithoutSize);
                    if (installFill) installFill.style.width = (state.progress || 0) + '%';
                    await new Promise(resolve => window.setTimeout(resolve, 900));
                    const poll = await fetch('/api/install-tool/' + encodeURIComponent(job.id));
                    state = await poll.json();
                    if (!poll.ok) throw new Error(state.detail || 'Не удалось получить состояние установки');
                }
                if (state.status === 'cancelled') {
                    if (installMessage) installMessage.textContent = window.i18n?.t('install_cancelled', 'Installation cancelled') || 'Installation cancelled';
                    return;
                }
                if (state.status !== 'success') throw new Error(state.error || 'Установка завершилась с ошибкой');
                const inputId = pathIds[tool] || '';
                const input = inputId ? document.getElementById(inputId) : null;
                if (input) {
                    input.value = state.result_path || destination;
                    input.dispatchEvent(new Event('input', { bubbles: true }));
                }
                if (installFill) {
                    installFill.style.width = '100%';
                    installFill.parentElement?.classList.remove('is-indeterminate');
                }
                if (installMessage) installMessage.textContent = translateInstallMessage(state.message || 'install_done');
                if (installPercent) installPercent.textContent = '100%';
                showToast(window.i18n?.t('install_success_toast', 'Component installed successfully.') || 'Component installed successfully.', 'success', 3500);
                if (tool === 'godot') await refreshGodotSourceVersion(true);
                toolsCheckedOnce = false;
                await checkBuildTools(true);
            } catch (error) {
                if (installMessage) installMessage.textContent = window.i18n?.t('install_failed', 'Installation failed') || 'Installation failed';
                showToast(String(error.message || error), 'error', 6000);
            } finally {
                installFill?.parentElement?.classList.remove('is-indeterminate');
                activeInstall = false;
                activeInstallJobId = null;
                if (cancelInstallButton) cancelInstallButton.disabled = true;
                buttons.forEach((item) => { item.disabled = false; });
            }
        });
    });

    document.getElementById('dependencyInstallCancel')?.addEventListener('click', async () => {
        if (!activeInstallJobId) return;
        const button = document.getElementById('dependencyInstallCancel');
        button.disabled = true;
        try {
            const response = await fetch('/api/install-tool/' + encodeURIComponent(activeInstallJobId) + '/cancel', { method: 'POST' });
            const result = await response.json();
            if (!response.ok) throw new Error(result.detail || 'Cancellation failed');
        } catch (error) {
            button.disabled = false;
            showToast(String(error.message || error), 'error', 5000);
        }
    });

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