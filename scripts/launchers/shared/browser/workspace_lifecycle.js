/* Service controls for the shared workspace. No request is required to open this page. */
(() => {
    let available = false, managed = false, seen = new Set(), refreshing = false, refreshAgain = false;
    let statusRevision = 0, last = null;
    const loadingContexts = new Map();
    const states = new Map();
    const listeners = new Set();
    let timer;
    function notify() {
        for (const listener of listeners) {
            try { listener(last); } catch (_) {}
        }
        globalThis.SpeechWorkspace?.lifecycle?.(last);
    }
    const $ = id => document.getElementById(id);
    const loaded = state => ['loaded', 'external', 'shared resident'].includes(state);
    function bind(stage) {
        const control = $(`load-${stage}`);
        if (!control) return;
        control.onclick = async () => {
            control.disabled = true;
            try { await setMode(stage, loaded(states.get(stage)) ? 'unloaded' : 'loaded', 'preload'); }
            catch (error) { $('status').textContent = error.message; }
            finally { control.disabled = false; }
        };
    }
    for (const stage of ['asr', 'llm', 'tts', 'image', 'video']) bind(stage);
    function showControl(stage, state, busy) {
        const control = $(`load-${stage}`);
        if (!control) return;
        states.set(stage, state);
        control.hidden = false;
        control.disabled = busy || state === 'loading';
        control.textContent = state === 'loading' ? 'Loading' : loaded(state) ? 'Unloaded' : 'Loaded';
    }
    function loading(stage, context = 'request', queued = false) {
        if (!managed) return;
        statusRevision++;
        const node = $(`residency-${stage}`);
        if (!node || (!queued && ['loaded', 'external', 'shared resident'].includes(node.dataset.state))) return;
        loadingContexts.set(stage, {context, queued});
        node.hidden = false;
        node.dataset.state = 'loading';
        const label = stage.toUpperCase();
        node.textContent = context === 'preload'
            ? `${queued ? 'Queued to preload' : 'Preloading'} ${label}...`
            : `Loading ${label} for request...`;
        $('lifecycle-note').textContent = context === 'preload'
            ? 'Preloading enabled stages...'
            : 'Loading models for request...';
    }
    async function refresh() {
        if (!managed) return;
        if (refreshing) { refreshAgain = true; return; }
        refreshing = true;
        const revision = statusRevision;
        try {
        const response = await fetch('/workspace/lifecycle', {cache: 'no-store'});
        if (revision !== statusRevision) { refreshAgain = true; return; }
        if (!response.ok) {
            if (response.status === 404) {
                // - a page served by a plain TTS proxy has no workspace behind it: the stages are not
                //   broken, so the badges go away instead of reporting each one as unavailable
                for (const stage of ['asr', 'tts', 'llm', 'image', 'video']) {
                    const node = $(`residency-${stage}`);
                    node.hidden = true;
                    node.textContent = '';
                    const control = $(`load-${stage}`);
                    if (control) control.hidden = true;
                }
                $('lifecycle-note').textContent = '';
                managed = false;
                last = null;
                notify();
                return;
            }
            $('lifecycle-note').textContent = 'Lifecycle controls unavailable.';
            $('load-enabled-models').disabled = true;
            $('unload-all').disabled = true;
            for (const stage of ['asr', 'tts', 'llm', 'image', 'video']) {
                const node = $(`residency-${stage}`);
                node.hidden = false;
                node.dataset.state = 'failed';
                node.textContent = `${stage.toUpperCase()} status unavailable`;
                const control = $(`load-${stage}`);
                if (control) control.disabled = true;
            }
            return;
        }
        const value = await response.json(); available = true;
        if (revision !== statusRevision) { refreshAgain = true; return; }
        const busy = globalThis.SpeechWorkspace?.busy() || false;
        $('load-enabled-models').disabled = busy;
        $('unload-all').disabled = busy;
        for (const [stage, service] of Object.entries(value.stages)) {
            const node = $(`residency-${stage}`);
            showControl(stage, service.state, busy);
            const labels = {unloaded: 'Unloaded', loading: 'Loading model...', loaded: 'Loaded', external: 'External service', failed: 'Failed', 'shared resident': 'Shared resident'};
            node.hidden = false;
            node.dataset.state = service.state;
            const pending = loadingContexts.get(stage);
            if (service.state === 'loading' && pending) {
                const name = stage.toUpperCase();
                node.textContent = pending.context === 'preload'
                    ? `${pending.queued ? 'Queued to preload' : 'Preloading'} ${name}...`
                    : `Loading ${name} for request...`;
            } else if (service.state === 'unloaded' && pending) {
                node.dataset.state = 'loading';
                const name = stage.toUpperCase();
                node.textContent = pending.context === 'preload'
                    ? `${pending.queued ? 'Queued to preload' : 'Preloading'} ${name}...`
                    : `Loading ${name} for request...`;
            } else {
                if (service.state !== 'loading') loadingContexts.delete(stage);
                const waiting = service.mode === 'on_demand_load' ? ' · starts on request'
                    : service.mode === 'on_demand_load_unload' ? ' · loads and unloads per request'
                    : service.mode === 'on_demand_load_evict' ? ' · starts on request, evicts when needed' : '';
                node.textContent = `${labels[service.state] || service.state}${service.state === 'unloaded' ? waiting : ''}${service.pid ? ` · PID ${service.pid}` : ''}`;
            }
        }
        $('lifecycle-note').textContent = '';
        $('lifecycle-log').textContent = `Log: ${value.log}`;
        for (const event of value.events) {
            const key = `${event.timestamp}:${event.id}`;
            if (seen.has(key)) continue;
            seen.add(key);
            const phase = event.phase === 'startup_ready' && event.includes_model_load ? 'startup + model ready' : event.phase.replaceAll('_', ' ');
            const result = event.error ? `failed · ${event.error}`
                : event.reason === 'evicted' ? `evicted for ${event.evicted_for}`
                : event.outcome || (event.reused ? 'external; load time unknown' : 'server time');
            globalThis.SpeechWorkspace?.record(`${event.stage.toUpperCase()} ${phase}`, event.duration_ms, result, event.model || 'Not recorded');
        }
        last = value;
        notify();
        } finally {
            refreshing = false;
            if (refreshAgain) {
                refreshAgain = false;
                refresh().catch(() => {});
            }
        }
    }
    async function setMode(stage, mode, context = 'request') {
        if (!available) throw new Error('Service lifecycle is not ready.');
        if (mode === 'loaded') loading(stage, context);
        else {
            statusRevision++;
            if (stage === 'all') loadingContexts.clear();
            else loadingContexts.delete(stage);
        }
        $('status').textContent = mode === 'loaded'
            ? `${context === 'preload' ? 'Preloading' : 'Loading'} ${stage.toUpperCase()}${context === 'preload' ? '' : ' for request'}...`
            : `${stage.toUpperCase()} ${mode.replaceAll('_', ' ')}.`;
        try {
            await SpeechTools.checked(await fetch('/workspace/lifecycle', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({stage, mode})}));
            await refresh();
        } catch (error) {
            if (mode === 'loaded') loadingContexts.delete(stage);
            await refresh(); throw error;
        }
    }
    function release(stage = 'all') {
        if (!managed) return;
        statusRevision++;
        if (stage === 'all') loadingContexts.clear();
        else loadingContexts.delete(stage);
        refresh().catch(() => {});
    }
    globalThis.SpeechLifecycle = {refresh, setMode, loading, release, available: () => available,
        snapshot: () => last,
        onChange(listener) {
            listeners.add(listener);
            if (last) {
                try { listener(last); } catch (_) {}
            }
            return () => listeners.delete(listener);
        }};
    async function initialize() {
        const response = await fetch('/proxy/config', {cache: 'no-store'});
        if (!response.ok) throw new Error(`Proxy configuration returned HTTP ${response.status}`);
        managed = true;
        await refresh();
        timer = setInterval(() => refresh().catch(() => {}), 2500);
    }
    initialize().catch(error => {
        $('lifecycle-note').textContent = `Lifecycle unavailable: ${error.message}`;
        for (const stage of ['asr', 'llm', 'tts', 'image', 'video']) {
            const node = $(`residency-${stage}`);
            node.dataset.state = 'failed';
            node.textContent = `${stage.toUpperCase()} status unavailable`;
        }
    });
    window.addEventListener('pagehide', () => { if (timer) clearInterval(timer); });
})();
