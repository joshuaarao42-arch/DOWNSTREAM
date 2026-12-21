type Platform = "tiktok" | "facebook" | "instagram";

type FormatId = "1080p" | "720p" | "480p" | "best" | "mp3" | "m4a";

interface FormatOption {
    id: FormatId;
    label: string;
    kind: "video" | "audio";
    ext: string;
    available: boolean;
    est_size: number | null;
}

interface InspectResult {
    url: string;
    platform: Platform;
    platform_label: string;
    id: string | null;
    title: string;
    uploader: string | null;
    thumbnail: string | null;
    duration: number | null;
    view_count: number | null;
    max_height: number | null;
    formats: FormatOption[];
}

type ServerState = "queued" | "downloading" | "processing" | "merging";

interface ProgressMsg {
    type: "progress";
    state: ServerState;
    progress: number;
    message: string;
    downloaded_bytes: number | null;
    total_bytes: number | null;
    speed: number | null;
    eta: number | null;
}

interface FileMsg {
    type: "file";
    filename: string;
    size: number;
    mime: string;
}

type StreamMsg = ProgressMsg | FileMsg | {
    type: "error";
    detail: string;
} | {
    type: "ping";
};

interface HistoryItem {
    url: string;
    title: string;
    thumbnail: string | null;
    platform: Platform;
    format: FormatId;
    at: number;
}

declare global {
    interface Window {
        DOWNSTREAM_CONFIG?: {
            apiBase?: string;
        };
    }
}

const API = (window.DOWNSTREAM_CONFIG?.apiBase || "").replace(/\/+$/, "");

const HISTORY_KEY = "downstream.history";

const HISTORY_MAX = 5;
const PLATFORM_LABEL: Record<Platform, string> = { tiktok: "TikTok", facebook: "Facebook", instagram: "Instagram" };
const PLATFORM_HOSTS: Array<[
    string,
    Platform
]> = [
    ["tiktok.com", "tiktok"], ["facebook.com", "facebook"], ["fb.watch", "facebook"], ["fb.com", "facebook"],
    ["instagram.com", "instagram"],
];
const $ = <T extends HTMLElement = HTMLElement>(sel: string): T => {
    const el = document.querySelector<T>(sel);
    if (!el)
        throw new Error(`Missing element ${sel}`);
    return el;
};
const icon = (id: string): string => `<svg aria-hidden="true"><use href="#i-${id}"/></svg>`;
const esc = (s: string): string => s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c] as string));
const els = {
    form: $<HTMLFormElement>("#fetch-form"),
    field: $("#search-field"),
    input: $<HTMLInputElement>("#url-input"),
    platformIcon: $("#platform-icon"),
    paste: $<HTMLButtonElement>("#paste-btn"),
    clear: $<HTMLButtonElement>("#clear-btn"),
    fetchBtn: $<HTMLButtonElement>("#fetch-btn"),
    hint: $("#url-hint"),
    skeleton: $("#skeleton"),
    result: $("#result"),
    thumb: $<HTMLImageElement>("#r-thumb"),
    rPlatform: $("#r-platform"),
    rDuration: $("#r-duration"),
    rTitle: $("#r-title"),
    rUploader: $("#r-uploader"),
    rViews: $("#r-views"),
    videoFormats: $("#video-formats"),
    audioFormats: $("#audio-formats"),
    downloadBtn: $<HTMLButtonElement>("#download-btn"),
    progress: $("#progress"),
    steps: $("#steps"),
    bar: $("#bar"),
    barFill: $("#bar-fill"),
    pMessage: $("#p-message"),
    pStats: $("#p-stats"),
    historySection: $("#history-section"),
    historyList: $("#history-list"),
    historyClear: $<HTMLButtonElement>("#history-clear"),
    toasts: $("#toasts"),
    tabs: $("#format-tabs"),
};

function formatBytes(n: number | null | undefined): string {
    if (!n || n <= 0)
        return "";
    const u = ["B", "KB", "MB", "GB"];
    let i = 0;
    let v = n;
    while (v >= 1024 && i < u.length - 1) {
        v /= 1024;
        i++;
    }
    return `${v.toFixed(v >= 100 || i === 0 ? 0 : 1)} ${u[i]}`;
}

function formatDuration(s: number | null): string {
    if (!s || s <= 0)
        return "";
    const t = Math.round(s);
    const h = Math.floor(t / 3600);
    const m = Math.floor((t % 3600) / 60);
    const sec = t % 60;
    const mm = h ? String(m).padStart(2, "0") : String(m);
    return `${h ? h + ":" : ""}${mm}:${String(sec).padStart(2, "0")}`;
}

function formatCount(n: number | null): string {
    if (n == null)
        return "";
    return new Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 1 }).format(n) + " views";
}

function timeAgo(ts: number): string {
    const s = Math.floor((Date.now() - ts) / 1000);
    if (s < 60)
        return "just now";
    if (s < 3600)
        return `${Math.floor(s / 60)} min ago`;
    if (s < 86400)
        return `${Math.floor(s / 3600)} h ago`;
    return `${Math.floor(s / 86400)} d ago`;
}
export function detectPlatform(raw: string): Platform | null {
    const parsed = parseUrl(raw);
    if (!parsed)
        return null;
    const host = parsed.hostname.toLowerCase().replace(/\.$/, "");
    for (const [domain, p] of PLATFORM_HOSTS)
        if (host === domain || host.endsWith("." + domain))
            return p;
    return null;
}

function parseUrl(raw: string): URL | null {
    let v = raw.trim();
    if (!v)
        return null;
    if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(v))
        v = "https://" + v;
    try {
        const u = new URL(v);
        return u.protocol === "http:" || u.protocol === "https:" ? u : null;
    }
    catch {
        return null;
    }
}

function validateUrl(raw: string): {
    ok: true;
    url: string;
    platform: Platform;
} | {
    ok: false;
    error: string;
} {
    const v = raw.trim();
    if (!v)
        return { ok: false, error: "Please paste a video link first." };
    if (v.length > 2048)
        return { ok: false, error: "That link is too long." };
    const u = parseUrl(v);
    if (!u)
        return { ok: false, error: "That doesn't look like a valid link." };
    if (u.username || u.password || (u.port && u.port !== "443" && u.port !== "80"))
        return { ok: false, error: "That link isn't allowed." };
    const platform = detectPlatform(v);
    if (!platform)
        return { ok: false, error: "Only TikTok, Facebook and Instagram links are supported." };
    const path = u.pathname.replace(/\/+$/, "");
    if (!path && !u.search)
        return { ok: false, error: `Paste a link to a specific ${PLATFORM_LABEL[platform]} video, not the home page.` };
    if (platform === "instagram" && !/\/(reels?|p|tv|stories)\//i.test(u.pathname + "/"))
        return { ok: false, error: "Use a Reel or post link, e.g. instagram.com/reel/…" };
    return { ok: true, url: u.toString(), platform };
}

class ApiError extends Error {
    constructor(message: string, public status: number) { super(message); }
}

async function api<T>(path: string, init?: RequestInit, timeoutMs = 60000): Promise<T> {
    const ctrl = new AbortController();
    const timer = window.setTimeout(() => ctrl.abort(), timeoutMs);
    try {
        const res = await fetch(API + path, { ...init, signal: ctrl.signal, headers: { "Content-Type": "application/json", ...(init?.headers || {}) } });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
            let msg = "Something went wrong. Please try again.";
            if (typeof data?.detail === "string")
                msg = data.detail;
            else if (Array.isArray(data?.detail))
                msg = "Invalid request.";
            throw new ApiError(msg, res.status);
        }
        return data as T;
    }
    catch (err) {
        if (err instanceof ApiError)
            throw err;
        if ((err as Error).name === "AbortError")
            throw new ApiError("The server took too long to respond. Please try again.", 504);
        throw new ApiError("Can't reach the DOWNSTREAM server. Check your connection.", 0);
    }
    finally {
        window.clearTimeout(timer);
    }
}

function toast(message: string, kind: "info" | "error" | "success" = "info", ms = 4800): void {
    const el = document.createElement("div");
    el.className = `toast toast--${kind}`;
    el.innerHTML = `${icon(kind === "error" ? "alert" : kind === "success" ? "check" : "link")}<span>${esc(message)}</span>`;
    els.toasts.appendChild(el);
    while (els.toasts.children.length > 3)
        els.toasts.firstElementChild?.remove();
    window.setTimeout(() => { el.classList.add("is-leaving"); el.addEventListener("animationend", () => el.remove(), { once: true }); }, ms);
}

let currentPlatform: Platform | null = null;

function updatePlatformUI(): void {
    const v = els.input.value;
    const p = detectPlatform(v);
    els.clear.hidden = !v;
    if (p === currentPlatform)
        return;
    currentPlatform = p;
    els.platformIcon.dataset.platform = p || "none";
    els.platformIcon.innerHTML = icon(p || "link");
    els.platformIcon.classList.remove("pop");
    void els.platformIcon.offsetWidth;
    if (p)
        els.platformIcon.classList.add("pop");
    document.querySelectorAll<HTMLElement>(".pill").forEach((pill) => pill.classList.toggle("is-active", pill.dataset.platform === p));
}

function setHint(text: string, error = false): void {
    els.hint.textContent = text;
    els.hint.classList.toggle("is-error", error);
    els.field.classList.toggle("is-invalid", error);
}

const DEFAULT_HINT = "Paste a public video link and press Fetch.";

let current: InspectResult | null = null;

let busy = false;

function setLoading(btn: HTMLButtonElement, loading: boolean, label?: string): void {
    btn.disabled = loading;
    btn.classList.toggle("is-loading", loading);
    const l = btn.querySelector(".btn__label");
    if (l && label)
        l.textContent = label;
}

async function inspect(raw: string): Promise<void> {
    if (busy)
        return;
    const v = validateUrl(raw);
    if (!v.ok) {
        setHint(v.error, true);
        els.input.focus();
        return;
    }
    setHint(`Detected ${PLATFORM_LABEL[v.platform]} · fetching details…`);
    busy = true;
    setLoading(els.fetchBtn, true, "Fetching");
    els.result.hidden = true;
    els.skeleton.hidden = false;
    try {
        const data = await api<InspectResult>("/api/inspect", { method: "POST", body: JSON.stringify({ url: v.url }) });
        current = data;
        renderResult(data);
        setHint(`Ready · choose a format below.`);
        els.result.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
    catch (err) {
        const msg = (err as Error).message;
        setHint(msg, true);
        toast(msg, "error");
    }
    finally {
        busy = false;
        els.skeleton.hidden = true;
        setLoading(els.fetchBtn, false, "Fetch");
    }
}

function renderResult(d: InspectResult): void {
    els.thumb.classList.remove("is-broken");
    if (d.thumbnail) {
        els.thumb.src = d.thumbnail;
        els.thumb.alt = `Thumbnail for ${d.title}`;
    }
    else {
        els.thumb.removeAttribute("src");
        els.thumb.classList.add("is-broken");
    }
    els.rPlatform.innerHTML = `${icon(d.platform)}${esc(d.platform_label)}`;
    els.rDuration.textContent = formatDuration(d.duration);
    els.rDuration.hidden = !d.duration;
    els.rTitle.textContent = d.title;
    els.rTitle.title = d.title;
    els.rUploader.textContent = d.uploader ? `by ${d.uploader}` : "";
    els.rViews.textContent = formatCount(d.view_count);
    const firstAvailable = d.formats.find((f) => f.kind === "video" && f.available && f.id !== "best")
        || d.formats.find((f) => f.available);
    const NAME: Record<FormatId, string> = { "1080p": "1080p", "720p": "720p", "480p": "480p", best: "Best", mp3: "MP3", m4a: "M4A" };
    const SPEC: Record<FormatId, string> = { "1080p": "MP4", "720p": "MP4", "480p": "MP4", best: "MP4 · highest available", mp3: "192 kbps", m4a: "AAC · high quality" };
    const html = (kind: "video" | "audio") => d.formats.filter((f) => f.kind === kind).map((f) => {
        const size = !f.available ? "unavailable" : f.est_size ? `~${formatBytes(f.est_size)}` : "size varies";
        return `<li class="fmt">
      <input type="radio" name="format" id="fmt-${f.id}" value="${f.id}" ${f.available ? "" : "disabled"} ${f.id === firstAvailable?.id ? "checked" : ""}>
      <label for="fmt-${f.id}"><span class="fmt__radio" aria-hidden="true"></span><span class="fmt__name">${esc(NAME[f.id])}</span><span class="fmt__spec">${esc(SPEC[f.id])}</span><span class="fmt__size">${esc(size)}</span></label>
    </li>`;
    }).join("");
    els.videoFormats.innerHTML = html("video");
    els.audioFormats.innerHTML = html("audio");
    setTab(firstAvailable?.kind || "video", false);
    resetProgress();
    els.downloadBtn.hidden = false;
    setLoading(els.downloadBtn, false, "Download");
    els.result.hidden = false;
}

function setTab(kind: "video" | "audio", selectFirst = true): void {
    els.tabs.querySelectorAll<HTMLButtonElement>("button[data-kind]").forEach((b) => {
        const on = b.dataset.kind === kind;
        b.classList.toggle("is-active", on);
        b.setAttribute("aria-selected", String(on));
    });
    els.videoFormats.hidden = kind !== "video";
    els.audioFormats.hidden = kind !== "audio";
    if (selectFirst) {
        const list = kind === "video" ? els.videoFormats : els.audioFormats;
        const checked = list.querySelector<HTMLInputElement>('input[name="format"]:checked');
        const first = list.querySelector<HTMLInputElement>('input[name="format"]:not(:disabled)');
        if (!checked && first)
            first.checked = true;
    }
}

const STEP_ORDER = ["fetch", "download", "process", "save"] as const;

type Step = typeof STEP_ORDER[number];

function setStep(step: Step | "done"): void {
    const idx = step === "done" ? STEP_ORDER.length : STEP_ORDER.indexOf(step);
    els.steps.querySelectorAll<HTMLElement>("li").forEach((li, i) => {
        li.classList.toggle("is-done", i < idx);
        li.classList.toggle("is-active", i === idx);
    });
}

function setProgress(pct: number, message: string, stats = ""): void {
    const v = Math.max(0, Math.min(100, pct));
    els.barFill.style.width = `${v}%`;
    els.bar.setAttribute("aria-valuenow", String(Math.round(v)));
    els.pMessage.textContent = message;
    els.pStats.textContent = stats;
}

function resetProgress(): void {
    els.progress.hidden = true;
    els.progress.classList.remove("is-error", "is-done");
    setStep("fetch");
    setProgress(0, "Starting…");
}

async function startDownload(): Promise<void> {
    if (!current || busy)
        return;
    const selected = document.querySelector<HTMLInputElement>('input[name="format"]:checked');
    if (!selected) {
        toast("Choose a format first.", "error");
        return;
    }
    const format = selected.value as FormatId;
    const item = current;
    busy = true;
    setLoading(els.downloadBtn, true, "Preparing…");
    els.progress.hidden = false;
    els.progress.classList.remove("is-error", "is-done");
    setStep("fetch");
    setProgress(2, "Sending request…");
    try {
        const file = await streamDownload(item.url, format);
        setStep("save");
        setProgress(100, "Saving to your device…", formatBytes(file.blob.size));
        saveBlob(file.blob, file.filename);
        setStep("done");
        els.progress.classList.add("is-done");
        setProgress(100, `Done! ${file.filename}`, formatBytes(file.blob.size));
        addHistory({ url: item.url, title: item.title, thumbnail: item.thumbnail, platform: item.platform, format, at: Date.now() });
        toast("Saved. Check your downloads folder.", "success");
        setLoading(els.downloadBtn, false, "Download again");
    }
    catch (err) {
        const msg = (err as Error).message;
        els.progress.classList.add("is-error");
        setProgress(100, msg);
        toast(msg, "error", 6500);
        setLoading(els.downloadBtn, false, "Try Again");
    }
    finally {
        busy = false;
    }
}

async function streamDownload(url: string, format: FormatId): Promise<{
    blob: Blob;
    filename: string;
}> {
    let res: Response;
    try {
        res = await fetch(API + "/api/download", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ url, format }),
        });
    }
    catch {
        throw new ApiError("Can't reach the DOWNSTREAM server. Check your connection.", 0);
    }
    if (!res.ok || !res.body) {
        const data = await res.json().catch(() => ({}));
        throw new ApiError(typeof data?.detail === "string" ? data.detail : "Something went wrong. Please try again.", res.status);
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let pending: Uint8Array = new Uint8Array(0);
    let header: FileMsg | null = null;
    const chunks: Uint8Array[] = [];
    let received = 0;
    const started = performance.now();
    const append = (a: Uint8Array, b: Uint8Array): Uint8Array => {
        const out = new Uint8Array(a.length + b.length);
        out.set(a);
        out.set(b, a.length);
        return out;
    };
    for (;;) {
        const { value, done } = await reader.read();
        if (value) {
            if (header) {
                chunks.push(value);
                received += value.length;
            }
            else {
                pending = append(pending, value);
                let nl: number;
                while (!header && (nl = pending.indexOf(10)) !== -1) {
                    const line = decoder.decode(pending.subarray(0, nl)).trim();
                    pending = pending.slice(nl + 1);
                    if (!line)
                        continue;
                    let msg: StreamMsg;
                    try {
                        msg = JSON.parse(line) as StreamMsg;
                    }
                    catch {
                        continue;
                    }
                    if (msg.type === "error")
                        throw new ApiError(msg.detail, 500);
                    if (msg.type === "progress")
                        showServerProgress(msg);
                    if (msg.type === "file") {
                        header = msg;
                        setStep("save");
                        setLoading(els.downloadBtn, true, "Saving…");
                        if (pending.length) {
                            chunks.push(pending);
                            received += pending.length;
                        }
                    }
                }
            }
            if (header) {
                const pct = header.size ? received / header.size : 1;
                const secs = (performance.now() - started) / 1000;
                setProgress(92 + pct * 8, `Transferring to your device ${Math.round(pct * 100)}%`, `${formatBytes(received)} / ${formatBytes(header.size)}${secs > 1 ? ` · ${formatBytes(received / secs)}/s` : ""}`);
            }
        }
        if (done)
            break;
    }
    if (!header)
        throw new ApiError("The server closed the connection early. Please try again.", 502);
    if (received < header.size)
        throw new ApiError("The download was interrupted. Please try again.", 502);
    return { blob: new Blob(chunks as BlobPart[], { type: header.mime }), filename: header.filename };
}

function showServerProgress(s: ProgressMsg): void {
    const stats = [
        s.total_bytes ? `${formatBytes(s.downloaded_bytes)} / ${formatBytes(s.total_bytes)}` : formatBytes(s.downloaded_bytes),
        s.speed ? `${formatBytes(s.speed)}/s` : "",
        s.eta != null && s.state === "downloading" ? `${s.eta}s left` : "",
    ].filter(Boolean).join(" · ");
    switch (s.state) {
        case "queued":
            setStep("fetch");
            setProgress(3, s.message);
            break;
        case "downloading":
            setStep(s.progress > 2 ? "download" : "fetch");
            setProgress(Math.max(4, s.progress * 0.92), s.progress > 2 ? `${s.message} ${Math.round(s.progress)}%` : s.message, stats);
            setLoading(els.downloadBtn, true, "Downloading…");
            break;
        case "merging":
        case "processing":
            setStep("process");
            setProgress(88, s.message);
            setLoading(els.downloadBtn, true, "Processing…");
            break;
    }
}

function saveBlob(blob: Blob, filename: string): void {
    const href = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = href;
    a.download = filename;
    a.style.display = "none";
    document.body.appendChild(a);
    a.click();
    window.setTimeout(() => { a.remove(); URL.revokeObjectURL(href); }, 60000);
}

function loadHistory(): HistoryItem[] {
    try {
        const raw = JSON.parse(localStorage.getItem(HISTORY_KEY) || "[]");
        return Array.isArray(raw) ? (raw as HistoryItem[]).filter((h) => h && typeof h.url === "string").slice(0, HISTORY_MAX) : [];
    }
    catch {
        return [];
    }
}

function saveHistory(items: HistoryItem[]): void {
    try {
        localStorage.setItem(HISTORY_KEY, JSON.stringify(items.slice(0, HISTORY_MAX)));
    }
    catch { }
}

function addHistory(item: HistoryItem): void {
    const items = loadHistory().filter((h) => !(h.url === item.url && h.format === item.format));
    items.unshift(item);
    saveHistory(items);
    renderHistory();
}

function renderHistory(): void {
    const items = loadHistory();
    els.historySection.hidden = items.length === 0;
    els.historyList.innerHTML = items.map((h, i) => {
        const thumb = h.thumbnail && /^https?:\/\//.test(h.thumbnail)
            ? `<img src="${esc(h.thumbnail)}" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.replaceWith(Object.assign(document.createElement('span'),{className:'h-thumb'}))">`
            : `<span class="h-thumb"></span>`;
        const fmt = h.format === "best" ? "Best MP4" : h.format.toUpperCase();
        return `<li class="h-item">${thumb}
      <div class="h-item__text"><strong title="${esc(h.title)}">${esc(h.title)}</strong>
      <small>${esc(PLATFORM_LABEL[h.platform] || "")} <span class="mono">${esc(fmt)} · ${timeAgo(h.at)}</span></small></div>
      <button class="ghost-btn" type="button" data-index="${i}" aria-label="Fetch again">${icon("redo")}</button></li>`;
    }).join("");
}

async function pasteFromClipboard(): Promise<void> {
    try {
        if (!navigator.clipboard?.readText)
            throw new Error("unsupported");
        const text = (await navigator.clipboard.readText()).trim();
        if (!text) {
            toast("Your clipboard is empty.", "error");
            return;
        }
        els.input.value = text;
        updatePlatformUI();
        const v = validateUrl(text);
        if (v.ok)
            void inspect(text);
        else
            setHint(v.error, true);
    }
    catch {
        els.input.focus();
        toast("Clipboard access was blocked. Press Ctrl+V (or long-press → Paste) in the box.", "info");
    }
}

function init(): void {
    renderHistory();
    setHint(DEFAULT_HINT);
    els.input.addEventListener("input", () => { updatePlatformUI(); if (els.hint.classList.contains("is-error"))
        setHint(DEFAULT_HINT); });
    els.input.addEventListener("paste", () => {
        window.setTimeout(() => { updatePlatformUI(); if (validateUrl(els.input.value).ok)
            void inspect(els.input.value); }, 0);
    });
    els.form.addEventListener("submit", (e) => { e.preventDefault(); void inspect(els.input.value); });
    els.paste.addEventListener("click", () => void pasteFromClipboard());
    els.clear.addEventListener("click", () => { els.input.value = ""; updatePlatformUI(); setHint(DEFAULT_HINT); els.input.focus(); });
    els.downloadBtn.addEventListener("click", () => void startDownload());
    els.tabs.addEventListener("click", (e) => {
        const b = (e.target as HTMLElement).closest<HTMLButtonElement>("button[data-kind]");
        if (b && !busy)
            setTab(b.dataset.kind as "video" | "audio");
    });
    els.thumb.addEventListener("error", () => els.thumb.classList.add("is-broken"));
    els.historyList.addEventListener("click", (e) => {
        const btn = (e.target as HTMLElement).closest<HTMLButtonElement>("button[data-index]");
        if (!btn)
            return;
        const h = loadHistory()[Number(btn.dataset.index)];
        if (!h)
            return;
        els.input.value = h.url;
        updatePlatformUI();
        window.scrollTo({ top: 0, behavior: "smooth" });
        void inspect(h.url);
    });
    els.historyClear.addEventListener("click", () => { saveHistory([]); renderHistory(); toast("History cleared."); });
    document.addEventListener("paste", (e) => {
        if (document.activeElement === els.input)
            return;
        const text = e.clipboardData?.getData("text")?.trim();
        if (text && detectPlatform(text)) {
            e.preventDefault();
            els.input.value = text;
            updatePlatformUI();
            void inspect(text);
        }
    });
    document.querySelectorAll<HTMLDetailsElement>("#faq-list details").forEach((d) => {
        d.addEventListener("toggle", () => {
            if (!d.open)
                return;
            document.querySelectorAll<HTMLDetailsElement>("#faq-list details").forEach((o) => { if (o !== d)
                o.open = false; });
        });
    });
    const shared = new URLSearchParams(location.search).get("url");
    if (shared) {
        els.input.value = shared;
        updatePlatformUI();
        void inspect(shared);
    }
    void fetch(`${API}/api/health`)
        .then((r) => { if (!r.ok)
        throw new Error(String(r.status)); })
        .catch(() => setHint(API
        ? "The download server is waking up or unreachable. If Fetch fails, wait 30 seconds and try again."
        : "Can't reach the DOWNSTREAM API. Check that the deployment finished, then reload.", !API));
}
init();
