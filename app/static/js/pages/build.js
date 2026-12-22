// build.js — вкладка «Сборка движка»
document.addEventListener('DOMContentLoaded', () => {
    const t = (key) => window.i18n?.t(key) || key;

    const switchTab = (tabSelector, contentSelector, dataAttr) => {
        document.querySelectorAll(tabSelector).forEach((tab) => {
            tab.addEventListener('click', function () {
                const target = this.dataset[dataAttr];
                document.querySelectorAll(tabSelector).forEach((tb) => tb.classList.remove('active'));
                document.querySelectorAll(contentSelector).forEach((tc) => tc.classList.remove('active'));
                this.classList.add('active');
                const content = document.querySelector(`${contentSelector}[data-${dataAttr}="${target}"]`);
                if (content) content.classList.add('active');
            });
        });
    };

    switchTab('.build-tab', '.build-tab-content', 'tab');

    const groupTabs = document.querySelectorAll('.group-tab');
    const groupContents = document.querySelectorAll('.group-content');
    const showGroup = (group) => {
        groupTabs.forEach((gt) => gt.classList.toggle('active', gt.dataset.group === group));
        groupContents.forEach((gc) => {
            gc.classList.toggle('active', gc.dataset.group === group);
            if (gc.dataset.group === group) {
                const subTabs = gc.querySelectorAll('.subgroup-tab');
                if (subTabs.length) {
                    subTabs.forEach((st) => st.classList.remove('active'));
                    subTabs[0].classList.add('active');
                    gc.querySelectorAll('.subgroup-content').forEach((sc) => {
                        sc.classList.toggle('active', sc.dataset.subgroup === subTabs[0].dataset.subgroup);
                    });
                }
            }
        });
    };
    groupTabs.forEach((gt) => gt.addEventListener('click', () => showGroup(gt.dataset.group)));

    document.querySelectorAll('.group-reset-btn').forEach((button) => {
        button.addEventListener('click', () => {
            const container = button.closest('.group-content, .subgroup-content');
            if (!container) return;
            container.querySelectorAll('[data-param-name]').forEach((control) => {
                if (control.type === 'checkbox') {
                    control.checked = false;
                } else if (control.tagName === 'SELECT') {
                    control.selectedIndex = 0;
                } else {
                    control.value = '';
                }
                control.dispatchEvent(new Event('change', { bubbles: true }));
            });
        });
    });

    switchTab('.subgroup-tab', '.subgroup-content', 'subgroup');
    if (groupTabs.length) showGroup(groupTabs[0].dataset.group);

    const existingFilesSelect = document.getElementById('existingFiles');
    const refreshFilesBtn = document.getElementById('refreshFilesBtn');
    const customPyNameInput = document.getElementById('customPyName');
    const customScriptSelect = document.getElementById('buildCustomPySelect');
    const buildProfileSelect = document.getElementById('buildProfileSelect');

    const customDir = () => (localStorage.getItem('app:customBuildScript') || '').trim();
    const savedBuildProfile = () => localStorage.getItem('app:selectedBuildProfile') || '';
    const savedCustomScript = () => localStorage.getItem('app:selectedCustomScript') || '';
    const loadProfileOptions = async () => {
        const path = customDir();
        const select = customScriptSelect;
        if (!select) return;
        const previousSelection = select.value || savedCustomScript();
        select.innerHTML = '';
        const empty = document.createElement('option');
        empty.value = '';
        empty.textContent = t('build_profile_none');
        select.appendChild(empty);
        if (!path) return;
        try {
            const response = await fetch(`/build/list-files?path=${encodeURIComponent(path)}`);
            const data = await response.json();
            if (data.ok && data.files) {
                data.files.forEach((name) => {
                    const option = document.createElement('option');
                    option.value = name;
                    option.textContent = name;
                    select.appendChild(option);
                });
            }
            if (Array.from(select.options).some((option) => option.value === previousSelection)) {
                select.value = previousSelection;
            }
        } catch (error) {
            console.error('Failed to load custom.py profiles:', error);
        }
    };

    const loadBuildProfileOptions = async () => {
        if (!buildProfileSelect) return;
        const path = savedPath('gdbuildProfilesPath');
        const previousSelection = buildProfileSelect.value || savedBuildProfile();
        buildProfileSelect.innerHTML = '';
        const empty = document.createElement('option');
        empty.value = '';
        empty.textContent = t('build_profile_none');
        buildProfileSelect.appendChild(empty);
        if (!path) return;
        try {
            const response = await fetch(`/build/list-build-profiles?path=${encodeURIComponent(path)}`);
            const data = await response.json();
            if (data.ok && data.files) {
                data.files.forEach((name) => {
                    const option = document.createElement('option');
                    option.value = name;
                    option.textContent = name;
                    buildProfileSelect.appendChild(option);
                });
            }
            if (Array.from(buildProfileSelect.options).some((option) => option.value === previousSelection)) {
                buildProfileSelect.value = previousSelection;
            }
        } catch (error) {
            console.error('Failed to load build profiles:', error);
        }
    };

    customScriptSelect?.addEventListener('change', () => {
        localStorage.setItem('app:selectedCustomScript', customScriptSelect.value);
    });
    buildProfileSelect?.addEventListener('change', () => {
        localStorage.setItem('app:selectedBuildProfile', buildProfileSelect.value);
    });

    // Обновляем динамические пустые option при переключении языка.
    window.addEventListener('language-changed', () => {
        loadProfileOptions();
        loadBuildProfileOptions();
    });

    const loadExistingCustomFiles = async () => {
        const path = customDir();
        if (!path) {
            existingFilesSelect.innerHTML = `<option value="">${t('custom_py_no_path')}</option>`;
            return;
        }
        const currentSelected = existingFilesSelect.value;
        try {
            const response = await fetch(`/build/list-files?path=${encodeURIComponent(path)}`);
            const data = await response.json();
            existingFilesSelect.innerHTML = '';
            if (!data.ok || !data.files?.length) {
                existingFilesSelect.innerHTML = `<option value="">${t('build_no_files')}</option>`;
                return;
            }
            data.files.forEach((name) => {
                const opt = document.createElement('option');
                opt.value = name;
                opt.textContent = name;
                existingFilesSelect.appendChild(opt);
            });
            const options = Array.from(existingFilesSelect.options);
            const selectedValue = currentSelected && options.some((opt) => opt.value === currentSelected)
                ? currentSelected : (options[0]?.value || '');
            existingFilesSelect.value = selectedValue;
            if (selectedValue) existingFilesSelect.dispatchEvent(new Event('change'));
        } catch {
            existingFilesSelect.innerHTML = `<option value="">${t('build_no_files')}</option>`;
        }
    };

    existingFilesSelect?.addEventListener('change', function () {
        if (this.value && customPyNameInput) customPyNameInput.value = this.value;
    });
    refreshFilesBtn?.addEventListener('click', loadExistingCustomFiles);
    document.getElementById('tabGenerateBtn')?.addEventListener('click', loadExistingCustomFiles);
    document.getElementById('tabEngineBtn')?.addEventListener('click', loadProfileOptions);

    const collectParams = () => {
        const params = {};
        document.querySelectorAll('.build-param-input').forEach((ctrl) => {
            if (ctrl.value) params[ctrl.dataset.paramName] = ctrl.value;
        });
        document.querySelectorAll('.build-param-checkbox:checked').forEach((box) => {
            params[box.dataset.paramName] = box.value;
        });
        return params;
    };

    document.getElementById('generateBtn')?.addEventListener('click', async () => {
        const path = customDir();
        if (!path) {
            showToast(t('custom_py_no_path'), 'error', 3000);
            return;
        }
        const filename = (customPyNameInput?.value || 'custom.py').trim();
        try {
            const response = await fetch('/build/generate-custom-py', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ folder: path, params: collectParams(), filename }),
            });
            const data = await response.json();
            showToast(`${t(data.message)}<br>${data.message_extra || ''}`, data.ok ? 'success' : 'error', 3000);
            loadExistingCustomFiles();
            loadProfileOptions();
        } catch (error) {
            showToast(`${t('build_generated_failed')} ${error}`, 'error', 3000);
        }
    });

    const applyParamsFromFile = (params) => {
        document.querySelectorAll('[data-param-name]').forEach((control) => {
            const name = control.dataset.paramName;
            if (params && name in params) {
                const value = params[name];
                if (control.type === 'checkbox') control.checked = ['yes', 'true', '1', true].includes(value);
                else control.value = value;
            } else if (control.type === 'checkbox') control.checked = false;
            else if (control.tagName === 'SELECT') {
                if (control.options.length) control.selectedIndex = 0;
            } else control.value = '';
        });
    };

    const getCustomPyFile = async function () {
        const selectedFile = this.value;
        if (!selectedFile) return;
        const path = customDir();
        try {
            const response = await fetch(`/build/get-custom-py/${encodeURIComponent(selectedFile)}?path=${encodeURIComponent(path)}`);
            const data = await response.json();
            applyParamsFromFile(data.params);
            if (customPyNameInput && customPyNameInput.value !== selectedFile) customPyNameInput.value = selectedFile;
        } catch (error) {
            showToast(error, 'error', 3000);
        }
    };
    existingFilesSelect?.addEventListener('change', getCustomPyFile);

    // --- Сборка WebAssembly ---
    const startBtn = document.getElementById('startEngineBuildBtn');
    const threadsToggle = document.getElementById('engineBuildThreads');
    const jobsInput = document.getElementById('engineBuildJobs');
    const wasmOptLevel = document.getElementById('engineWasmOptLevel');
    const wasmOptFlags = Array.from(document.querySelectorAll('input[name="wasmOptFlag"]'));
    const stopBtn = document.getElementById('stopEngineBuildBtn');
    const openBtn = document.getElementById('openEngineBuildFolderBtn');
    const statusEl = document.getElementById('engineBuildStatus');
    const logEl = document.getElementById('engineBuildLog');
    const resultEl = document.getElementById('engineBuildResult');
    const buildProgress = document.getElementById('engineBuildProgress');
    const buildProgressFill = document.getElementById('engineBuildProgressFill');
    const buildProgressText = document.getElementById('engineBuildProgressText');
    let activeJobId = null;
    let logOffset = 0;
    let pollHandle = null;
    let outputDir = '';
    let detectedProgress = null;
    let currentBuildActivity = '';
    let notifiedFinishedJobId = null;

    const readConsoleProgress = (line) => {
        const trimmedLine = line.trim();
        if (!trimmedLine || trimmedLine.startsWith('$ ')) return;

        // SCons/compiler output is task-oriented, not percentage-oriented.
        // Never mistake percentages in compiler diagnostics for build completion.
        currentBuildActivity = trimmedLine.slice(0, 160);
        // Godot/SCons prints progress as "[ 42%]" at the beginning of output lines.
        const percentMatch = trimmedLine.match(/\[\s*(\d{1,3})%\]/);
        if (percentMatch) {
            const percent = Math.max(0, Math.min(100, Number(percentMatch[1])));
            detectedProgress = { percent, label: trimmedLine.slice(0, 120) };
        } else {
            const counterMatch = trimmedLine.match(/\[\s*(\d+)\s*\/\s*(\d+)\s*\]/);
            if (counterMatch && Number(counterMatch[2]) > 0) {
                const percent = Math.min(100, Math.round(Number(counterMatch[1]) / Number(counterMatch[2]) * 100));
                detectedProgress = { percent, label: trimmedLine.slice(0, 120) };
            }
        }

        if (buildProgress && buildProgressText) {
            buildProgress.classList.add('is-active');
            buildProgress.classList.remove('is-complete', 'is-error');
            if (detectedProgress) {
                buildProgress.classList.remove('is-active');
                buildProgressFill.style.width = `${detectedProgress.percent}%`;
                buildProgressText.textContent = `${detectedProgress.percent}%`;
            } else {
                buildProgressText.textContent = t('build_status_running');
            }
            buildProgressText.title = trimmedLine;
        }
    };

    const savedPath = (key) => (localStorage.getItem(`app:${key}`) || '').trim();
    const buildTitle = document.getElementById('buildTitle');
    const buildGodotVersion = document.getElementById('buildGodotVersion');
    const godotSourceCurrent = document.getElementById('godotSourceCurrent');
    const godotVersionSelect = document.getElementById('godotSourceVersion');
    const refreshGodotVersion = () => {
        const currentLabel = (godotSourceCurrent?.textContent || '').trim();
        const sourcePath = (document.getElementById('engineSrcPath')?.value || '').trim();
        const selectedSourceVersion = sourcePath ? (godotVersionSelect?.value || '').trim() : '';
        const version = currentLabel && !/not detected|не определена|не обнаружена/i.test(currentLabel)
            ? currentLabel
            : selectedSourceVersion;
        const unknown = !version || version === '—' || /not detected|не определена|не обнаружена/i.test(version);
        if (buildTitle) {
            buildTitle.textContent = unknown ? t('build_title') : `${t('build_title')} (${version})`;
        }
        if (buildGodotVersion) {
            buildGodotVersion.textContent = unknown ? '—' : version;
        }
    };

    refreshGodotVersion();
    window.addEventListener('godot-source-version-checking', () => {
        if (buildGodotVersion) buildGodotVersion.classList.add('is-loading');
    });
    window.addEventListener('godot-source-version-updated', () => {
        if (buildGodotVersion) buildGodotVersion.classList.remove('is-loading');
        refreshGodotVersion();
    });
    window.addEventListener('language-changed', refreshGodotVersion);
    window.addEventListener('build-path-reset', (event) => {
        const inputId = event.detail?.inputId;
        if (inputId === 'customBuildScript') {
            loadExistingCustomFiles();
            loadProfileOptions();
        } else if (inputId === 'gdbuildProfilesPath') {
            loadBuildProfileOptions();
        }
    });

    document.getElementById('tabEngineBtn')?.addEventListener('click', () => {
        loadBuildProfileOptions();
        loadProfileOptions();
    });

    const setBuildProgress = (state) => {
        if (!buildProgress || !buildProgressFill || !buildProgressText) return;
        const active = state === 'starting' || state === 'running';
        buildProgress.classList.toggle('is-active', active && !detectedProgress);
        buildProgress.classList.toggle('is-complete', state === 'success');
        buildProgress.classList.toggle('is-error', state === 'error' || state === 'stopped');
        buildProgressFill.style.width = state === 'success' ? '100%' : (detectedProgress && state === 'running' ? `${detectedProgress.percent}%` : (active ? '34%' : '0%'));
        const labels = {
            idle: 'build_status_idle',
            starting: 'build_status_starting',
            running: 'build_status_running',
            success: 'build_status_success',
            error: 'build_status_error',
            stopped: 'build_status_stopped',
        };
        buildProgressText.textContent = state === 'success' ? '100%' : (detectedProgress && state === 'running' ? `${detectedProgress.percent}%` : t(labels[state] || labels.idle));
        if (state === 'running' && currentBuildActivity) buildProgressText.title = currentBuildActivity;
        else if (state !== 'running') buildProgressText.removeAttribute('title');
    };

    const setBuildStatus = (state) => {
        const labels = {
            idle: 'build_status_idle',
            starting: 'build_status_starting',
            running: 'build_status_running',
            success: 'build_status_success',
            error: 'build_status_error',
            stopped: 'build_status_stopped',
        };
        statusEl.dataset.state = state;
        statusEl.textContent = t(labels[state] || labels.idle);
        setBuildProgress(state);
    };

    const pollBuild = async () => {
        if (!activeJobId) return;
        try {
            const response = await fetch(`/build/status/${activeJobId}?offset=${logOffset}`);
            const data = await response.json();
            if (!response.ok) throw new Error(data.detail || 'build_status_failed');
            if (data.logs?.length) {
                data.logs.forEach(readConsoleProgress);
                logEl.textContent += data.logs.join('\n') + '\n';
                logEl.scrollTop = logEl.scrollHeight;
            }
            logOffset = data.next_offset || logOffset;
            setBuildStatus(data.status);
            outputDir = data.output_dir || outputDir;
            const finished = ['success', 'error', 'stopped'].includes(data.status);
            startBtn.disabled = !finished;
            stopBtn.disabled = finished;
            openBtn.disabled = !outputDir;
            if (finished) {
                clearInterval(pollHandle);
                pollHandle = null;
                resultEl.textContent = data.status === 'success'
                    ? `${t('build_result_success')} ${outputDir}`
                    : (data.error || (data.return_code !== null ? `${t('build_exit_code')} ${data.return_code}` : t('build_result_stopped')));
                if (notifiedFinishedJobId !== activeJobId) {
                    notifiedFinishedJobId = activeJobId;
                    if (data.status === 'success') showToast(t('build_result_success'), 'success', 4500);
                    else showToast(data.error || t(data.status === 'stopped' ? 'build_result_stopped' : 'build_status_error'), 'error', 5000);
                }
            }
        } catch (error) {
            resultEl.textContent = String(error);
            clearInterval(pollHandle);
            pollHandle = null;
            startBtn.disabled = false;
            stopBtn.disabled = true;
            setBuildStatus('error');
            showToast(String(error), 'error', 5000);
        }
    };

    startBtn?.addEventListener('click', async () => {
        const sourcePath = savedPath('engineSrcPath');
        const emsdkPath = savedPath('emsdkPath');
        if (!sourcePath || !emsdkPath) {
            showToast(t('build_paths_required'), 'error', 3000);
            return;
        }
        const jobs = Math.max(1, Math.min(128, Number(jobsInput?.value) || 1));
        const target = document.getElementById('engineBuildTarget').value;
        startBtn.disabled = true;
        stopBtn.disabled = true;
        openBtn.disabled = true;
        logEl.textContent = '';
        resultEl.textContent = '';
        logOffset = 0;
        detectedProgress = null;
        currentBuildActivity = '';
        buildProgressText?.removeAttribute('title');
        setBuildStatus('starting');
        try {
            const response = await fetch('/build/run-build', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    source_path: sourcePath,
                    emsdk_path: emsdkPath,
                    target,
                    jobs,
                    threads: threadsToggle?.checked || false,
                    keep_going: document.getElementById('engineBuildKeepGoing')?.checked || false,
                    explain_build: document.getElementById('engineBuildExplain')?.checked || false,
                    build_profile_name: buildProfileSelect.value,
                    profile_dir: savedPath('gdbuildProfilesPath'),
                    custom_script_name: customScriptSelect.value,
                    custom_dir: customDir(),
                    wasm_opt_path: savedPath('wasmOptPath'),
                    apply_wasm_opt: document.getElementById('applyWasmOpt')?.checked || false,
                    wasm_opt_level: wasmOptLevel?.value || '-Oz',
                    wasm_opt_flags: wasmOptFlags.filter((flag) => flag.checked).map((flag) => flag.value),
                }),
            });
            const data = await response.json();
            if (!response.ok) throw new Error(data.detail || 'build_start_failed');
            activeJobId = data.id;
            outputDir = data.output_dir || '';
            stopBtn.disabled = false;
            pollHandle = setInterval(pollBuild, 1000);
            await pollBuild();
        } catch (error) {
            setBuildStatus('error');
            resultEl.textContent = t(String(error.message || error));
            startBtn.disabled = false;
            stopBtn.disabled = true;
            showToast(t(String(error.message || error)), 'error', 4000);
        }
    });

    stopBtn?.addEventListener('click', async () => {
        if (!activeJobId) return;
        stopBtn.disabled = true;
        try {
            await fetch(`/build/stop-build/${activeJobId}`, { method: 'POST' });
            await pollBuild();
        } catch (error) {
            resultEl.textContent = String(error);
        }
    });

    openBtn?.addEventListener('click', async () => {
        if (!outputDir) return;
        try {
            const response = await fetch(`/api/open-folder/${encodeURIComponent(outputDir)}`);
            const data = await response.json();
            if (!data.ok) showToast(t('toast_open_folder_failed'), 'error', 3000);
        } catch (error) {
            showToast(String(error), 'error', 3000);
        }
    });

    loadExistingCustomFiles();
    loadProfileOptions();
    loadBuildProfileOptions();
});
