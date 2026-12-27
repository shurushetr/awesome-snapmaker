/**
 * app.js
 *
 * Core frontend logic for the Awesome Snapmaker List SPA.
 * Handles YAML data fetching, strict DOMPurify/DOM-node XSS-safe rendering,
 * multi-lingual i18n, dynamic search/filtering, local storage persistence,
 * and URL state routing.
 */

// Single Canonical Locale Manifest (all lowercase codes)
const LOCALE_MANIFEST = [
    { code: 'en', label: '🌐 English (EN)', template: '01-submit-resource-en.yml', rtl: false },
    { code: 'ar', label: 'العربية (AR)', template: '02-submit-resource-ar.yml', rtl: true },
    { code: 'da', label: 'Dansk (DA)', template: '03-submit-resource-da.yml', rtl: false },
    { code: 'de', label: 'Deutsch (DE)', template: '04-submit-resource-de.yml', rtl: false },
    { code: 'en-pirate', label: '🏴‍☠️ English Pirate', template: '05-submit-resource-en-pirate.yml', rtl: false },
    { code: 'es', label: 'Español (ES)', template: '06-submit-resource-es.yml', rtl: false },
    { code: 'fr', label: 'Français (FR)', template: '07-submit-resource-fr.yml', rtl: false },
    { code: 'he', label: 'עברית (HE)', template: '08-submit-resource-he.yml', rtl: true },
    { code: 'it', label: 'Italiano (IT)', template: '09-submit-resource-it.yml', rtl: false },
    { code: 'pl', label: 'Polski (PL)', template: '10-submit-resource-pl.yml', rtl: false },
    { code: 'ru', label: 'Русский (RU)', template: '11-submit-resource-ru.yml', rtl: false },
    { code: 'zh-cn', label: '简体中文 (ZH-CN)', template: '12-submit-resource-zh-cn.yml', rtl: false },
    { code: 'zh-hk', label: '繁體中文 (ZH-HK)', template: '13-submit-resource-zh-hk.yml', rtl: false }
];

const LOCALE_MAP = Object.fromEntries(LOCALE_MANIFEST.map(item => [item.code, item]));
const DEFAULT_REPO_URL = 'https://github.com/shurushetr/awesome-snapmaker';
const ALLOWED_IMG_CLASSES = new Set(['float-left', 'float-right']);
const DOMPURIFY_CONFIG = {
    ALLOWED_TAGS: [
        'p', 'br', 'strong', 'em', 'b', 'i', 'code', 'pre',
        'ul', 'ol', 'li', 'a', 'img', 'blockquote',
        'table', 'thead', 'tbody', 'tr', 'th', 'td',
        'h1', 'h2', 'h3', 'h4', 'h5', 'h6'
    ],
    ALLOWED_ATTR: ['href', 'src', 'alt', 'title', 'class', 'target', 'rel', 'width', 'height'],
    ALLOW_DATA_ATTR: false,
    RETURN_DOM_FRAGMENT: true
};

// Global State
let allRecords = [];
let fuse;
let translations = {};
let currentLang = 'en';
let projectInfo = null;
let hadSearchQuery = false;
let domPurifyHookRegistered = false;

const activeFilters = {
    machine: new Set(),
    tool: new Set(),
    type: new Set(),
    official: new Set(),
    difficulty: new Set(),
    cost: new Set(),
    language: new Set()
};
const excludedFilters = {
    machine: new Set(),
    tool: new Set(),
    type: new Set(),
    official: new Set(),
    difficulty: new Set(),
    cost: new Set(),
    language: new Set()
};

// DOM Elements
const DOM = {
    title: document.getElementById('site-title'),
    titleLink: document.getElementById('site-title-link'),
    description: document.getElementById('site-description'),
    authorLink: document.getElementById('author-link'),
    repoLink: document.getElementById('repo-link'),
    forumLink: document.getElementById('forum-link'),
    translateLink: document.getElementById('translate-link'),
    submitLink: document.getElementById('submit-resource-link'),
    headerBg: document.getElementById('site-header'),
    recordsContainer: document.getElementById('records-container'),
    searchInput: document.getElementById('search-input'),
    sortSelect: document.getElementById('sort-select'),
    filterMachine: document.getElementById('filter-machine'),
    filterTool: document.getElementById('filter-tool'),
    filterType: document.getElementById('filter-type'),
    filterOfficial: document.getElementById('filter-official'),
    filterDifficulty: document.getElementById('filter-difficulty'),
    filterCost: document.getElementById('filter-cost'),
    filterLanguage: document.getElementById('filter-language'),
    showFavoritesBtn: document.getElementById('show-favorites'),
    limitInput: document.getElementById('limit-input'),
    clearFiltersBtn: document.getElementById('clear-filters'),
    shareViewBtn: document.getElementById('share-view-btn'),
    resultCount: document.getElementById('result-count'),
    jumpTopBtn: document.getElementById('jump-top'),
    replayTourBtn: document.getElementById('tour-btn')
};

// Available Tags (Populated dynamically from data.yml allowed_tags)
const TAGS = {
    machine: [],
    tool: [],
    type: [],
    official: [],
    difficulty: [],
    cost: [],
    language: []
};

function t(key, fallback = '') {
    const dict = translations[currentLang] || translations.en || {};
    if (Object.prototype.hasOwnProperty.call(dict, key) && typeof dict[key] === 'string') {
        return dict[key];
    }
    if (translations.en && typeof translations.en[key] === 'string') {
        return translations.en[key];
    }
    return fallback;
}

// Strict URL Validators (Block javascript:, data:, vbscript:, credentials, etc.)
function safeExternalUrl(raw) {
    if (typeof raw !== 'string') return null;
    const trimmed = raw.trim();
    if (!trimmed) return null;
    try {
        const parsed = new URL(trimmed);
        if (parsed.protocol !== 'https:' && parsed.protocol !== 'http:') return null;
        if (parsed.username || parsed.password) return null;
        return parsed.href;
    } catch {
        return null;
    }
}

function safeMarkdownHref(raw) {
    if (typeof raw !== 'string') return null;
    const trimmed = raw.trim();
    if (!trimmed) return null;
    if (/^mailto:[^\s<>]+$/i.test(trimmed)) return trimmed;
    return safeExternalUrl(trimmed);
}

function safeImageSrc(raw) {
    if (typeof raw !== 'string') return null;
    const trimmed = raw.trim();
    if (!trimmed) return null;
    // Allow root-relative /images/... paths without traversal
    if (trimmed.startsWith('/images/') && !trimmed.includes('..') && !trimmed.startsWith('//')) {
        if (window.location.protocol === 'file:') {
            const prefix = document.querySelector('meta[name="is-localized"]') ? '../' : '';
            return prefix + trimmed.slice(1);
        }
        return trimmed;
    }
    return safeExternalUrl(trimmed);
}

// Configure DOMPurify hook once to restrict classes and validate URLs
function configureDomPurify() {
    if (domPurifyHookRegistered || !window.DOMPurify) return;
    window.DOMPurify.addHook('afterSanitizeAttributes', (node) => {
        if (node.nodeType !== Node.ELEMENT_NODE) return;

        if (node.hasAttribute('class')) {
            if (node.tagName === 'IMG') {
                const kept = node.getAttribute('class')
                    .split(/\s+/)
                    .filter(cls => ALLOWED_IMG_CLASSES.has(cls));
                if (kept.length > 0) {
                    node.setAttribute('class', kept.join(' '));
                } else {
                    node.removeAttribute('class');
                }
            } else {
                node.removeAttribute('class');
            }
        }

        if (node.tagName === 'A') {
            const cleanHref = safeMarkdownHref(node.getAttribute('href'));
            if (!cleanHref) {
                node.removeAttribute('href');
                node.removeAttribute('target');
                node.removeAttribute('rel');
            } else {
                node.setAttribute('href', cleanHref);
                node.setAttribute('target', '_blank');
                node.setAttribute('rel', 'noopener noreferrer');
            }
        }

        if (node.tagName === 'IMG') {
            const cleanSrc = safeImageSrc(node.getAttribute('src'));
            if (!cleanSrc) {
                node.remove();
                return;
            }
            node.setAttribute('src', cleanSrc);
            node.setAttribute('loading', 'lazy');
            node.setAttribute('decoding', 'async');
            for (const dim of ['width', 'height']) {
                if (node.hasAttribute(dim) && !/^\d{1,4}$/.test(node.getAttribute(dim))) {
                    node.removeAttribute(dim);
                }
            }
        }
    });
    domPurifyHookRegistered = true;
}

// Pre-compile and sanitize Markdown description once per record
function compileRecordDescription(markdownText) {
    if (!markdownText || typeof markdownText !== 'string') return null;
    const tpl = document.createElement('template');
    if (window.marked && window.DOMPurify) {
        const rawHtml = window.marked.parse(markdownText, { gfm: true, breaks: false });
        const cleanFragment = window.DOMPurify.sanitize(rawHtml, DOMPURIFY_CONFIG);
        tpl.content.appendChild(cleanFragment);
    } else {
        // Fail closed: render plain text if sanitizer library is unavailable
        const p = document.createElement('p');
        p.textContent = markdownText;
        tpl.content.appendChild(p);
    }
    return tpl;
}

// Normalize BCP-47 locale tags to lowercase manifest keys
function normalizeLocaleCode(raw) {
    if (!raw || typeof raw !== 'string') return null;
    const lower = raw.trim().toLowerCase().replace(/_/g, '-');
    if (LOCALE_MAP[lower]) return lower;
    if (lower === 'zh-tw' || lower === 'zh-mo' || lower.startsWith('zh-hant')) return 'zh-hk';
    if (lower === 'zh' || lower === 'zh-sg' || lower.startsWith('zh-hans')) return 'zh-cn';
    const base = lower.split('-')[0];
    if (LOCALE_MAP[base]) return base;
    return null;
}

function detectLocale() {
    const pathSegments = window.location.pathname.split('/').filter(Boolean);
    const pathLang = pathSegments.length > 0 ? normalizeLocaleCode(pathSegments[0]) : null;
    if (pathLang) {
        localStorage.setItem('lang', pathLang);
        return pathLang;
    }

    const savedLang = normalizeLocaleCode(localStorage.getItem('lang'));
    if (savedLang) {
        if (localStorage.getItem('lang') !== savedLang) {
            localStorage.setItem('lang', savedLang);
        }
        return savedLang;
    }

    const candidates = Array.isArray(navigator.languages) && navigator.languages.length > 0
        ? navigator.languages
        : [navigator.language];
    for (const candidate of candidates) {
        const matched = normalizeLocaleCode(candidate);
        if (matched) return matched;
    }
    return 'en';
}

function getRepoBaseUrl() {
    const candidate = projectInfo && projectInfo.repo_url ? safeExternalUrl(projectInfo.repo_url) : null;
    const base = candidate || DEFAULT_REPO_URL;
    return base.endsWith('/') ? base.slice(0, -1) : base;
}

function getLocalizedIssueTemplateUrl() {
    const localeEntry = LOCALE_MAP[currentLang] || LOCALE_MAP.en;
    return `${getRepoBaseUrl()}/issues/new?template=${localeEntry.template}`;
}

function getLocalizedTranslateUrl() {
    const localeEntry = LOCALE_MAP[currentLang] || LOCALE_MAP.en;
    return `${getRepoBaseUrl()}/blob/main/locales/${localeEntry.code}.yml`;
}

// Initialize the Application
async function init() {
    try {
        configureDomPurify();
        const prefix = document.querySelector('meta[name="is-localized"]') ? '../' : '';

        // Detect locale before rendering so localized header links and redirects work cleanly
        currentLang = detectLocale();

        if (currentLang !== 'en' && (window.location.pathname === '/' || window.location.pathname.endsWith('/index.html'))) {
            if (window.location.protocol.startsWith('http')) {
                window.location.href = `/${currentLang}/` + window.location.search + window.location.hash;
                return;
            }
        }

        const requests = [
            fetch(prefix + 'data.yml'),
            fetch(prefix + 'locales/en.yml')
        ];
        if (currentLang !== 'en') {
            requests.push(fetch(prefix + `locales/${currentLang}.yml`));
        }

        const [dataResponse, enResponse, targetResponse] = await Promise.all(requests);
        if (!dataResponse.ok) throw new Error('data.yml network response was not ok');
        if (!enResponse.ok) throw new Error('locales/en.yml network response was not ok');

        const [dataYamlText, enYamlText] = await Promise.all([
            dataResponse.text(),
            enResponse.text()
        ]);

        const data = jsyaml.load(dataYamlText);
        const enDict = jsyaml.load(enYamlText) || {};
        translations.en = enDict;

        if (currentLang !== 'en') {
            if (targetResponse && targetResponse.ok) {
                const targetDict = jsyaml.load(await targetResponse.text()) || {};
                translations[currentLang] = Object.assign({}, enDict, targetDict);
            } else {
                translations[currentLang] = enDict;
            }
        }

        projectInfo = data.project_info || null;

        // Dynamically set TAGS from data.yml so it remains the single source of truth
        if (data.allowed_tags) {
            TAGS.machine = data.allowed_tags.machine_type || [];
            TAGS.tool = data.allowed_tags.machine_tool_type || [];
            TAGS.type = data.allowed_tags.record_type || [];
            TAGS.official = data.allowed_tags.official_flag || [];
            TAGS.difficulty = data.allowed_tags.difficulty || [];
            TAGS.cost = data.allowed_tags.cost || [];
            TAGS.language = data.allowed_tags.language || [];
        }

        // Pre-compile sanitized Markdown descriptions once at data load
        allRecords = (data.records || []).map(record => {
            record._descTemplate = compileRecordDescription(record.description);
            return record;
        });

        setupI18n();
        setupProjectInfo(projectInfo);
        setupFilters();
        setupFuse();

        // Parse URL state before rendering
        loadStateFromURL();
        hadSearchQuery = Boolean(DOM.searchInput.value.trim());

        setupEventListeners();
        applyFiltersAndRender();

        // Deep linking: Check if URL has hash to scroll to
        if (window.location.hash) {
            setTimeout(() => {
                const targetId = decodeURIComponent(window.location.hash.substring(1));
                const targetRecord = allRecords.find(r => r.id === targetId);
                if (targetRecord) {
                    clearAllFilters();
                    const element = document.getElementById(targetId);
                    if (element) {
                        element.scrollIntoView({ behavior: 'smooth', block: 'start' });
                        element.classList.add('card-highlight');
                        setTimeout(() => element.classList.remove('card-highlight'), 2000);
                    }
                }
            }, 300);
        }

        // Launch Interactive Tour for First-time Visitors
        if (!localStorage.getItem('awesomeTourCompleted')) {
            const hasParams = window.location.search.length > 0 || window.location.hash.length > 0;
            if (!hasParams) {
                setTimeout(initTour, 600);
            } else {
                setTimeout(showTourPrompt, 600);
            }
        }
    } catch (error) {
        console.error('Error loading application data:', error);
        DOM.recordsContainer.replaceChildren();
        const errEl = document.createElement('p');
        errEl.className = 'error-state';
        errEl.setAttribute('role', 'alert');
        errEl.textContent = t('ui_load_error', 'Could not load the resource list. Reload the page to try again.');
        DOM.recordsContainer.appendChild(errEl);
    }
}

// i18n Logic
function setupI18n() {
    const langDropdown = document.getElementById('lang-dropdown');
    if (langDropdown) {
        langDropdown.replaceChildren();
        LOCALE_MANIFEST.forEach(entry => {
            const option = document.createElement('option');
            option.value = entry.code;
            option.textContent = entry.label;
            langDropdown.appendChild(option);
        });
        langDropdown.value = currentLang;
        langDropdown.addEventListener('change', (e) => {
            const newLang = normalizeLocaleCode(e.target.value) || 'en';
            localStorage.setItem('lang', newLang);
            if (window.location.protocol.startsWith('http')) {
                const targetPath = newLang === 'en' ? '/' : `/${newLang}/`;
                window.location.href = targetPath + window.location.search + window.location.hash;
            } else {
                window.location.reload();
            }
        });
    }

    applyTranslationsDOM();
}

function applyTranslationsDOM() {
    const localeEntry = LOCALE_MAP[currentLang] || LOCALE_MAP.en;
    document.documentElement.lang = localeEntry.code;
    document.documentElement.dir = localeEntry.rtl ? 'rtl' : 'ltr';

    document.querySelectorAll('[data-i18n]').forEach(el => {
        const key = el.getAttribute('data-i18n');
        const val = t(key);
        if (val) el.textContent = val;
    });

    document.querySelectorAll('[data-i18n-placeholder]').forEach(el => {
        const key = el.getAttribute('data-i18n-placeholder');
        const val = t(key);
        if (val) el.setAttribute('placeholder', val);
    });

    document.querySelectorAll('[data-i18n-aria-label]').forEach(el => {
        const key = el.getAttribute('data-i18n-aria-label');
        const val = t(key);
        if (val) el.setAttribute('aria-label', val);
    });

    document.querySelectorAll('[data-i18n-title]').forEach(el => {
        const key = el.getAttribute('data-i18n-title');
        const val = t(key);
        if (val) el.setAttribute('title', val);
    });
}

function getTranslatedTag(tag, category) {
    if (category === 'machine' && String(tag).toUpperCase() !== 'UNIVERSAL') return String(tag);
    if (!tag) return '';
    const tagStr = String(tag);
    const key = 'tag_' + tagStr.toLowerCase().replace(/\s+/g, '_');
    return t(key, tagStr);
}

// Setup Header Info (called AFTER locale load; never overwrites title anchor)
function setupProjectInfo(info) {
    if (!info) return;

    const titleText = t('ui_title', info.title || 'Awesome Snapmaker List');
    const descText = t('ui_subtitle', info.description || '');

    if (DOM.titleLink) {
        DOM.titleLink.textContent = titleText;
        const safeSite = safeExternalUrl(info.site_url);
        DOM.titleLink.setAttribute('href', safeSite || '/');
    }

    if (DOM.description) {
        DOM.description.textContent = descText;
    }

    const safeAuthor = safeExternalUrl(info.author_link);
    if (DOM.authorLink && safeAuthor) {
        DOM.authorLink.href = safeAuthor;
        DOM.authorLink.textContent = t('ui_contact_author', `By ${info.author_name}`);
    }

    const safeRepo = safeExternalUrl(info.repo_url);
    if (DOM.repoLink && safeRepo) {
        DOM.repoLink.href = safeRepo;
        DOM.repoLink.textContent = t('ui_contribute', info.repo_text || 'Contribute');
    }

    const safeForum = safeExternalUrl(info.forum_url);
    if (DOM.forumLink && safeForum) {
        DOM.forumLink.href = safeForum;
        DOM.forumLink.textContent = t('ui_discuss', info.forum_text || 'Discuss');
    }

    if (DOM.translateLink) {
        DOM.translateLink.href = getLocalizedTranslateUrl();
    }

    if (DOM.submitLink) {
        DOM.submitLink.href = getLocalizedIssueTemplateUrl();
    }

    const safeHero = safeImageSrc(info.hero_image);
    if (DOM.headerBg && safeHero) {
        DOM.headerBg.style.backgroundImage = `url("${safeHero.replace(/"/g, '%22')}")`;
    }
}

// Setup Filter Buttons dynamically
function setupFilters() {
    createFilterGroup(DOM.filterMachine, 'machine', TAGS.machine);
    createFilterGroup(DOM.filterTool, 'tool', TAGS.tool);
    createFilterGroup(DOM.filterType, 'type', TAGS.type);
    createFilterGroup(DOM.filterOfficial, 'official', TAGS.official);
    createFilterGroup(DOM.filterDifficulty, 'difficulty', TAGS.difficulty);
    createFilterGroup(DOM.filterCost, 'cost', TAGS.cost);
    createFilterGroup(DOM.filterLanguage, 'language', TAGS.language);
}

function createFilterGroup(container, category, tags) {
    if (!container) return;
    container.replaceChildren();
    tags.forEach(tag => {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'filter-btn';
        btn.dataset.value = tag;
        btn.dataset.category = category;
        btn.textContent = getTranslatedTag(tag, category);
        btn.addEventListener('click', handleFilterClick);
        container.appendChild(btn);
    });
}

// Setup Fuse.js for searching
function setupFuse() {
    const options = {
        keys: [
            { name: 'title', weight: 4 },
            { name: 'description', weight: 2 },
            { name: 'author_name', weight: 1 },
            { name: 'tags.machine_type', weight: 1.5 },
            { name: 'tags.machine_tool_type', weight: 1.5 },
            { name: 'tags.record_type', weight: 1.5 },
            { name: 'tags.official_flag', weight: 1.5 },
            { name: 'tags.free_tags', weight: 2 },
            { name: 'difficulty', weight: 0.5 },
            { name: 'cost', weight: 0.5 },
            { name: 'extra_buttons.label', weight: 1 },
            { name: 'extra_buttons.link', weight: 0.5 }
        ],
        threshold: 0.3,
        ignoreLocation: true,
        useExtendedSearch: true,
        ignoreFieldNorm: false,
        includeScore: true
    };
    fuse = new Fuse(allRecords, options);
}

function copyTextToClipboard(text, onSuccess) {
    if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(text).then(onSuccess).catch(err => console.error('Failed to copy link:', err));
        return;
    }
    const textArea = document.createElement('textarea');
    textArea.value = text;
    textArea.style.position = 'fixed';
    textArea.style.left = '-999999px';
    textArea.style.top = '-999999px';
    document.body.appendChild(textArea);
    textArea.focus();
    textArea.select();
    try {
        document.execCommand('copy');
        onSuccess();
    } catch (err) {
        console.error('Fallback clipboard copy failed:', err);
    }
    document.body.removeChild(textArea);
}

// Setup Event Listeners
function setupEventListeners() {
    DOM.searchInput.addEventListener('input', () => {
        const hasQuery = Boolean(DOM.searchInput.value.trim());
        // Only auto-switch sort to relevance on empty -> non-empty transition
        if (!hadSearchQuery && hasQuery) {
            DOM.sortSelect.value = 'relevance';
        } else if (hadSearchQuery && !hasQuery && DOM.sortSelect.value === 'relevance') {
            DOM.sortSelect.value = 'newest';
        }
        hadSearchQuery = hasQuery;
        applyFiltersAndRender();
    });

    DOM.sortSelect.addEventListener('change', () => applyFiltersAndRender());
    DOM.limitInput.addEventListener('input', () => applyFiltersAndRender());
    DOM.clearFiltersBtn.addEventListener('click', clearAllFilters);

    if (DOM.shareViewBtn) {
        DOM.shareViewBtn.addEventListener('click', () => {
            const url = window.location.href;
            const originalLabel = t('ui_btn_share', 'Share View');
            copyTextToClipboard(url, () => {
                const originalWidth = DOM.shareViewBtn.style.minWidth;
                DOM.shareViewBtn.style.minWidth = DOM.shareViewBtn.offsetWidth + 'px';
                DOM.shareViewBtn.textContent = t('ui_copied', 'Copied!');
                DOM.shareViewBtn.classList.add('btn-copied');

                setTimeout(() => {
                    DOM.shareViewBtn.textContent = originalLabel;
                    DOM.shareViewBtn.classList.remove('btn-copied');
                    DOM.shareViewBtn.style.minWidth = originalWidth;
                }, 2000);
            });
        });
    }

    if (DOM.showFavoritesBtn) {
        DOM.showFavoritesBtn.addEventListener('click', () => {
            const isActive = DOM.showFavoritesBtn.dataset.active === 'true';
            const nextState = !isActive;
            DOM.showFavoritesBtn.dataset.active = String(nextState);
            DOM.showFavoritesBtn.setAttribute('aria-pressed', String(nextState));
            DOM.showFavoritesBtn.classList.toggle('primary-btn', nextState);
            DOM.showFavoritesBtn.classList.toggle('secondary-btn', !nextState);
            applyFiltersAndRender();
        });
    }

    if (DOM.replayTourBtn) {
        DOM.replayTourBtn.addEventListener('click', () => {
            localStorage.removeItem('awesomeTourCompleted');
            clearAllFilters();
            window.scrollTo({ top: 0, behavior: 'smooth' });
            setTimeout(initTour, 300);
        });
    }

    window.addEventListener('scroll', () => {
        const visible = (document.body.scrollTop > 300 || document.documentElement.scrollTop > 300);
        DOM.jumpTopBtn.classList.toggle('is-visible', visible);
    }, { passive: true });

    DOM.jumpTopBtn.addEventListener('click', () => {
        window.scrollTo({ top: 0, behavior: 'smooth' });
    });

    // Theme Toggle Logic
    const themeBtn = document.getElementById('theme-toggle');
    if (themeBtn) {
        const savedTheme = localStorage.getItem('theme');
        if (savedTheme === 'light' || savedTheme === 'dark') {
            document.documentElement.setAttribute('data-theme', savedTheme);
        }

        themeBtn.addEventListener('click', () => {
            const currentTheme = document.documentElement.getAttribute('data-theme');
            let newTheme;
            if (currentTheme === 'dark') {
                newTheme = 'light';
            } else if (currentTheme === 'light') {
                newTheme = 'dark';
            } else {
                const prefersDark = window.matchMedia('(prefers-color-scheme: dark)').matches;
                newTheme = prefersDark ? 'light' : 'dark';
            }
            document.documentElement.setAttribute('data-theme', newTheme);
            localStorage.setItem('theme', newTheme);
        });
    }
}

function handleFilterClick(e) {
    e.preventDefault();
    const btn = e.currentTarget;
    const category = btn.dataset.category;
    const value = btn.dataset.value;

    if (activeFilters[category].has(value)) {
        activeFilters[category].delete(value);
        excludedFilters[category].add(value);
        btn.classList.remove('included');
        btn.classList.add('excluded');
    } else if (excludedFilters[category].has(value)) {
        excludedFilters[category].delete(value);
        btn.classList.remove('excluded');
    } else {
        activeFilters[category].add(value);
        btn.classList.add('included');
    }

    applyFiltersAndRender();
}

function clearAllFilters() {
    Object.keys(activeFilters).forEach(cat => activeFilters[cat].clear());
    Object.keys(excludedFilters).forEach(cat => excludedFilters[cat].clear());

    document.querySelectorAll('.tag-filters button.filter-btn').forEach(btn => {
        btn.classList.remove('excluded', 'included');
    });
    DOM.searchInput.value = '';
    hadSearchQuery = false;
    DOM.sortSelect.value = 'newest';
    DOM.limitInput.value = '';

    if (DOM.showFavoritesBtn) {
        DOM.showFavoritesBtn.dataset.active = 'false';
        DOM.showFavoritesBtn.setAttribute('aria-pressed', 'false');
        DOM.showFavoritesBtn.classList.remove('primary-btn');
        DOM.showFavoritesBtn.classList.add('secondary-btn');
    }

    applyFiltersAndRender();
}

function readFavorites() {
    try {
        const parsed = JSON.parse(localStorage.getItem('favorites') || '[]');
        return Array.isArray(parsed) ? parsed : [];
    } catch {
        return [];
    }
}

// Main processing function
function applyFiltersAndRender() {
    let results = [...allRecords];
    const query = DOM.searchInput.value.trim();

    // 1. Search filtering (preserves user's chosen sort order while searching)
    if (query) {
        const searchResults = fuse.search(query);
        results = searchResults.map(result => result.item);
    } else if (DOM.sortSelect.value === 'relevance') {
        DOM.sortSelect.value = 'newest';
    }

    const showFavs = DOM.showFavoritesBtn && DOM.showFavoritesBtn.dataset.active === 'true';
    const savedFavorites = showFavs ? new Set(readFavorites()) : null;

    // 2. Tag Filtering (AND across categories, OR within categories)
    results = results.filter(record => {
        const recTags = record.tags || {};

        const hasExcludedList = (recordTags, excludedSet) =>
            excludedSet.size > 0 && Array.isArray(recordTags) && recordTags.some(tag => excludedSet.has(tag));
        const hasExcludedScalar = (recordVal, excludedSet) =>
            excludedSet.size > 0 && Boolean(recordVal) && excludedSet.has(recordVal);

        if (
            hasExcludedList(recTags.machine_type, excludedFilters.machine) ||
            hasExcludedList(recTags.machine_tool_type, excludedFilters.tool) ||
            hasExcludedList(recTags.record_type, excludedFilters.type) ||
            hasExcludedList(recTags.official_flag, excludedFilters.official) ||
            hasExcludedScalar(record.difficulty, excludedFilters.difficulty) ||
            hasExcludedScalar(record.cost, excludedFilters.cost) ||
            hasExcludedScalar(record.language, excludedFilters.language)
        ) {
            return false;
        }

        if (savedFavorites && !savedFavorites.has(record.id)) {
            return false;
        }

        const machineMatch = activeFilters.machine.size === 0 ||
            (Array.isArray(recTags.machine_type) && recTags.machine_type.some(m => activeFilters.machine.has(m)));
        const toolMatch = activeFilters.tool.size === 0 ||
            (Array.isArray(recTags.machine_tool_type) && recTags.machine_tool_type.some(tl => activeFilters.tool.has(tl)));
        const typeMatch = activeFilters.type.size === 0 ||
            (Array.isArray(recTags.record_type) && recTags.record_type.some(ty => activeFilters.type.has(ty)));
        const officialMatch = activeFilters.official.size === 0 ||
            (Array.isArray(recTags.official_flag) && recTags.official_flag.some(of => activeFilters.official.has(of)));
        const diffMatch = activeFilters.difficulty.size === 0 ||
            (record.difficulty && activeFilters.difficulty.has(record.difficulty));
        const costMatch = activeFilters.cost.size === 0 ||
            (record.cost && activeFilters.cost.has(record.cost));
        const languageMatch = activeFilters.language.size === 0 ||
            (record.language && activeFilters.language.has(record.language));

        return machineMatch && toolMatch && typeMatch && officialMatch && diffMatch && costMatch && languageMatch;
    });

    // 3. Sorting
    const sortOrder = DOM.sortSelect.value;
    if (sortOrder !== 'relevance') {
        results.sort((a, b) => {
            const dateA = new Date(a.date_added || 0).getTime();
            const dateB = new Date(b.date_added || 0).getTime();
            return sortOrder === 'newest' ? dateB - dateA : dateA - dateB;
        });
    }

    // 4. Limit count
    const limitStr = DOM.limitInput.value.trim();
    const limit = parseInt(limitStr, 10);
    if (!Number.isNaN(limit) && limit > 0) {
        results = results.slice(0, limit);
    }

    updateURL(query, sortOrder, limitStr, showFavs);
    renderRecords(results);
}

// URL State Management
function loadStateFromURL() {
    const params = new URLSearchParams(window.location.search);

    if (params.has('q')) {
        DOM.searchInput.value = params.get('q');
    }
    if (params.has('sort')) {
        const sortVal = params.get('sort');
        if (['relevance', 'newest', 'oldest'].includes(sortVal)) {
            DOM.sortSelect.value = sortVal;
        }
    } else if (DOM.searchInput.value.trim()) {
        DOM.sortSelect.value = 'relevance';
    }
    if (params.has('limit')) {
        DOM.limitInput.value = params.get('limit');
    }
    if (params.get('fav') === 'true' && DOM.showFavoritesBtn) {
        DOM.showFavoritesBtn.dataset.active = 'true';
        DOM.showFavoritesBtn.setAttribute('aria-pressed', 'true');
        DOM.showFavoritesBtn.classList.remove('secondary-btn');
        DOM.showFavoritesBtn.classList.add('primary-btn');
    }

    const categories = ['machine', 'tool', 'type', 'official', 'difficulty', 'cost', 'language'];
    categories.forEach(cat => {
        if (params.has('inc_' + cat)) {
            params.get('inc_' + cat).split('|').filter(Boolean).forEach(v => activeFilters[cat].add(v));
        }
        if (params.has('exc_' + cat)) {
            params.get('exc_' + cat).split('|').filter(Boolean).forEach(v => excludedFilters[cat].add(v));
        }
    });

    document.querySelectorAll('.tag-filters button.filter-btn').forEach(btn => {
        const cat = btn.dataset.category;
        const val = btn.dataset.value;
        if (activeFilters[cat] && activeFilters[cat].has(val)) {
            btn.classList.add('included');
        } else if (excludedFilters[cat] && excludedFilters[cat].has(val)) {
            btn.classList.add('excluded');
        }
    });
}

function updateURL(query, sortOrder, limitStr, showFavs) {
    const params = new URLSearchParams();

    if (query) params.set('q', query);
    if (sortOrder && sortOrder !== 'newest') params.set('sort', sortOrder);
    if (limitStr) params.set('limit', limitStr);
    if (showFavs) params.set('fav', 'true');

    const categories = ['machine', 'tool', 'type', 'official', 'difficulty', 'cost', 'language'];
    categories.forEach(cat => {
        if (activeFilters[cat].size > 0) {
            params.set('inc_' + cat, Array.from(activeFilters[cat]).join('|'));
        }
        if (excludedFilters[cat].size > 0) {
            params.set('exc_' + cat, Array.from(excludedFilters[cat]).join('|'));
        }
    });

    const newUrl = window.location.pathname + (params.toString() ? '?' + params.toString() : '') + window.location.hash;
    window.history.replaceState(null, '', newUrl);
}

function createLinkIconSvg() {
    const svgNS = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(svgNS, 'svg');
    svg.setAttribute('width', '18');
    svg.setAttribute('height', '18');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('fill', 'none');
    svg.setAttribute('stroke', 'currentColor');
    svg.setAttribute('stroke-width', '2');
    svg.setAttribute('stroke-linecap', 'round');
    svg.setAttribute('stroke-linejoin', 'round');
    svg.setAttribute('aria-hidden', 'true');

    const path1 = document.createElementNS(svgNS, 'path');
    path1.setAttribute('d', 'M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71');
    const path2 = document.createElementNS(svgNS, 'path');
    path2.setAttribute('d', 'M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71');

    svg.appendChild(path1);
    svg.appendChild(path2);
    return svg;
}

function createTagSpan(text, extraClass = '') {
    const span = document.createElement('span');
    span.className = extraClass ? `tag ${extraClass}` : 'tag';
    span.textContent = text;
    return span;
}

// XSS-Safe DOM Rendering Logic (ZERO innerHTML)
function renderRecords(records) {
    const itemsFoundTxt = t('ui_items_found', 'items found');
    const itemFoundTxt = t('ui_item_found', 'item found');
    const contentAuthorTxt = t('ui_content_author', 'Content Author:');
    const addedTxt = t('ui_added', 'Added:');
    const viewResourceTxt = t('ui_view_resource', 'View Resource');
    const toggleFavLabel = t('ui_aria_toggle_favorite', 'Toggle favorite');
    const copyLinkLabel = t('ui_aria_copy_link', 'Copy direct share link');

    DOM.resultCount.textContent = `${records.length} ${records.length !== 1 ? itemsFoundTxt : itemFoundTxt}`;
    DOM.recordsContainer.replaceChildren();

    const savedFavorites = new Set(readFavorites());

    if (records.length === 0) {
        const emptyEl = document.createElement('p');
        emptyEl.className = 'empty-state';
        emptyEl.textContent = t('ui_no_results', 'No matching resources found. Try adjusting your search or clearing filters.');
        DOM.recordsContainer.appendChild(emptyEl);
        return;
    }

    const fragment = document.createDocumentFragment();

    records.forEach(record => {
        const card = document.createElement('article');
        card.className = 'card';
        card.id = String(record.id || '');

        // Card Header
        const header = document.createElement('div');
        header.className = 'card-header';

        const h3 = document.createElement('h3');
        h3.className = 'card-title';

        const isFav = savedFavorites.has(record.id);
        const favBtn = document.createElement('button');
        favBtn.type = 'button';
        favBtn.className = isFav ? 'favorite-btn is-active' : 'favorite-btn';
        favBtn.dataset.id = String(record.id || '');
        favBtn.setAttribute('aria-label', toggleFavLabel);
        favBtn.setAttribute('title', toggleFavLabel);
        favBtn.setAttribute('aria-pressed', String(isFav));
        favBtn.textContent = '★';
        favBtn.addEventListener('click', () => toggleFavorite(favBtn));
        h3.appendChild(favBtn);

        const titleAnchor = document.createElement('a');
        titleAnchor.href = `#${encodeURIComponent(String(record.id || ''))}`;
        titleAnchor.textContent = String(record.title || '');
        h3.appendChild(titleAnchor);

        const shareUrl = `${window.location.origin}/r/${encodeURIComponent(String(record.id || ''))}/`;
        const copyBtn = document.createElement('button');
        copyBtn.type = 'button';
        copyBtn.className = 'copy-link-btn';
        copyBtn.dataset.link = shareUrl;
        copyBtn.setAttribute('aria-label', copyLinkLabel);
        copyBtn.setAttribute('title', copyLinkLabel);
        copyBtn.appendChild(createLinkIconSvg());
        copyBtn.addEventListener('click', () => {
            copyTextToClipboard(shareUrl, () => {
                copyBtn.replaceChildren();
                const check = document.createElement('span');
                check.className = 'copy-link-check';
                check.textContent = '✓';
                copyBtn.appendChild(check);
                setTimeout(() => {
                    copyBtn.replaceChildren(createLinkIconSvg());
                }, 2000);
            });
        });
        h3.appendChild(copyBtn);
        header.appendChild(h3);

        // Card Meta (Author + Date)
        const meta = document.createElement('div');
        meta.className = 'card-meta';
        meta.appendChild(document.createTextNode(`${contentAuthorTxt} `));

        const safeAuthorUrl = safeExternalUrl(record.author_link);
        const authorName = String(record.author_name || '');
        if (safeAuthorUrl) {
            const authorAnchor = document.createElement('a');
            authorAnchor.href = safeAuthorUrl;
            authorAnchor.target = '_blank';
            authorAnchor.rel = 'noopener noreferrer';
            authorAnchor.textContent = authorName;
            meta.appendChild(authorAnchor);
        } else {
            meta.appendChild(document.createTextNode(authorName));
        }

        meta.appendChild(document.createTextNode(` | ${addedTxt} ${String(record.date_added || '')}`));
        header.appendChild(meta);
        card.appendChild(header);

        // Pre-compiled Sanitized Description
        if (record._descTemplate) {
            const descDiv = document.createElement('div');
            descDiv.className = 'card-description';
            descDiv.appendChild(record._descTemplate.content.cloneNode(true));
            card.appendChild(descDiv);
        }

        // Card Footer (Tags + Actions)
        const footer = document.createElement('div');
        footer.className = 'card-footer';

        const tagsDiv = document.createElement('div');
        tagsDiv.className = 'card-tags';
        const recTags = record.tags || {};

        if (Array.isArray(recTags.machine_type)) {
            recTags.machine_type.forEach(tag => tagsDiv.appendChild(createTagSpan(getTranslatedTag(tag, 'machine'), 'machine')));
        }
        if (Array.isArray(recTags.machine_tool_type)) {
            recTags.machine_tool_type.forEach(tag => tagsDiv.appendChild(createTagSpan(getTranslatedTag(tag, 'tool'), 'tool')));
        }
        if (Array.isArray(recTags.record_type)) {
            recTags.record_type.forEach(tag => tagsDiv.appendChild(createTagSpan(getTranslatedTag(tag, 'type'), 'type')));
        }
        if (Array.isArray(recTags.official_flag)) {
            recTags.official_flag.forEach(tag => {
                const cls = tag === 'UNOFFICIAL' ? 'unofficial' : 'official';
                tagsDiv.appendChild(createTagSpan(getTranslatedTag(tag, 'official'), cls));
            });
        }
        if (record.difficulty && record.difficulty !== 'N/A') {
            tagsDiv.appendChild(createTagSpan(getTranslatedTag(record.difficulty, 'difficulty'), 'difficulty'));
        }
        if (record.cost && record.cost !== 'N/A') {
            tagsDiv.appendChild(createTagSpan(getTranslatedTag(record.cost, 'cost'), 'cost'));
        }
        if (record.language && record.language !== 'N/A') {
            tagsDiv.appendChild(createTagSpan(getTranslatedTag(record.language, 'language'), 'language'));
        }
        if (Array.isArray(recTags.free_tags)) {
            recTags.free_tags.forEach(tag => tagsDiv.appendChild(createTagSpan(String(tag))));
        }

        footer.appendChild(tagsDiv);

        const actionsDiv = document.createElement('div');
        actionsDiv.className = 'card-actions';

        const safeOrigUrl = safeExternalUrl(record.original_link);
        if (safeOrigUrl) {
            const primaryLink = document.createElement('a');
            primaryLink.href = safeOrigUrl;
            primaryLink.className = 'btn primary-btn';
            primaryLink.target = '_blank';
            primaryLink.rel = 'noopener noreferrer';
            primaryLink.textContent = viewResourceTxt;
            actionsDiv.appendChild(primaryLink);
        }

        if (Array.isArray(record.extra_buttons)) {
            record.extra_buttons.forEach(btn => {
                const safeExtraUrl = safeExternalUrl(btn && btn.link);
                if (!safeExtraUrl) return;
                const extraLink = document.createElement('a');
                extraLink.href = safeExtraUrl;
                extraLink.className = 'btn secondary-btn';
                extraLink.target = '_blank';
                extraLink.rel = 'noopener noreferrer';
                extraLink.textContent = String(btn.label || '');
                actionsDiv.appendChild(extraLink);
            });
        }

        footer.appendChild(actionsDiv);
        card.appendChild(footer);
        fragment.appendChild(card);
    });

    DOM.recordsContainer.appendChild(fragment);
}

function toggleFavorite(btnElement) {
    const id = btnElement.dataset.id;
    let savedFavorites = readFavorites();

    if (savedFavorites.includes(id)) {
        savedFavorites = savedFavorites.filter(f => f !== id);
        btnElement.classList.remove('is-active');
        btnElement.setAttribute('aria-pressed', 'false');
    } else {
        savedFavorites.push(id);
        btnElement.classList.add('is-active');
        btnElement.setAttribute('aria-pressed', 'true');
    }

    localStorage.setItem('favorites', JSON.stringify(savedFavorites));
}

// UI Tour Animation Helpers
function simulateClickAnimation(element, callback) {
    if (!element) {
        if (callback) callback();
        return;
    }
    const originalTransition = element.style.transition;
    const originalTransform = element.style.transform;
    const originalFilter = element.style.filter;

    element.style.transition = 'transform 0.15s ease-in-out, filter 0.15s ease-in-out';
    element.style.transform = 'scale(0.9)';
    element.style.filter = 'brightness(0.8)';

    setTimeout(() => {
        element.style.transform = originalTransform;
        element.style.filter = originalFilter;
        setTimeout(() => {
            element.style.transition = originalTransition;
            if (callback) callback();
        }, 50);
    }, 150);
}

function simulateTypewriting(inputElement, text, callback) {
    if (!inputElement) return;
    inputElement.value = '';
    let i = 0;
    const interval = setInterval(() => {
        inputElement.value += text.charAt(i);
        i++;
        inputElement.dispatchEvent(new Event('input', { bubbles: true }));
        if (i >= text.length) {
            clearInterval(interval);
            if (callback) callback();
        }
    }, 120);
}

function showTourPrompt() {
    const overlay = document.getElementById('tour-prompt-overlay');
    if (!overlay) {
        initTour();
        return;
    }

    overlay.hidden = false;

    const skipBtn = document.getElementById('tour-prompt-skip');
    const takeBtn = document.getElementById('tour-prompt-take');

    if (skipBtn) {
        skipBtn.onclick = () => {
            overlay.hidden = true;
            localStorage.setItem('awesomeTourCompleted', 'true');
        };
    }

    if (takeBtn) {
        takeBtn.onclick = () => {
            overlay.hidden = true;
            localStorage.setItem('awesomeTourReturnUrl', window.location.href);
            window.history.replaceState(null, '', window.location.pathname);
            clearAllFilters();
            initTour();
        };
    }
}

function initTour() {
    if (!window.driver) return;

    const driverObj = window.driver.js.driver({
        showProgress: true,
        showButtons: ['next', 'previous', 'close'],
        nextBtnText: t('tour_btn_next', 'Next →'),
        prevBtnText: t('tour_btn_prev', '← Back'),
        doneBtnText: t('tour_btn_done', 'Got it!'),
        closeBtnText: t('tour_btn_skip', 'Skip'),
        onHighlighted: () => {
            if (driverObj) {
                const state = driverObj.getState();
                const total = driverObj.getConfig().steps.length;
                const pct = ((state.activeIndex + 1) / total) * 100;
                const popover = document.querySelector('.driver-popover');
                if (popover) {
                    popover.style.setProperty('--progress-width', `${pct}%`);
                }
            }
        },
        onDestroyed: () => {
            localStorage.setItem('awesomeTourCompleted', 'true');
            const returnUrl = localStorage.getItem('awesomeTourReturnUrl');
            if (returnUrl) {
                localStorage.removeItem('awesomeTourReturnUrl');
                // Validate same-origin return URL before redirecting
                try {
                    const parsedReturn = new URL(returnUrl, window.location.origin);
                    if (parsedReturn.origin !== window.location.origin) return;
                } catch {
                    return;
                }

                const overlay = document.createElement('div');
                overlay.className = 'modal-overlay';
                overlay.style.zIndex = '9999';
                const box = document.createElement('div');
                box.className = 'modal-content';
                const msg = document.createElement('p');
                msg.textContent = t('tour_return_msg', 'Taking you back to the link information you came for...');
                box.appendChild(msg);
                overlay.appendChild(box);
                document.body.appendChild(overlay);

                setTimeout(() => {
                    window.location.href = returnUrl;
                }, 1500);
            }
        },
        steps: [
            {
                popover: {
                    title: t('tour_step1_title'),
                    description: t('tour_step1_desc')
                },
                onHighlightStarted: () => {
                    clearAllFilters();
                }
            },
            {
                element: '#search-input',
                popover: {
                    title: t('tour_step2_title'),
                    description: t('tour_step2_desc'),
                    side: 'bottom',
                    align: 'start'
                },
                onHighlightStarted: () => {
                    clearAllFilters();
                    simulateTypewriting(DOM.searchInput, 'PAXX12', () => applyFiltersAndRender());
                }
            },
            {
                element: '#result-count',
                popover: {
                    title: t('tour_step2b_title'),
                    description: t('tour_step2b_desc'),
                    side: 'bottom',
                    align: 'start'
                }
            },
            {
                element: '#paxx12-firmware-for-snapmaerk-u1-7',
                popover: {
                    title: t('tour_step2c_title'),
                    description: t('tour_step2c_desc'),
                    side: 'top',
                    align: 'start'
                }
            },
            {
                element: '#filter-machine button[data-value="U1"]',
                popover: {
                    title: t('tour_step3_title'),
                    description: t('tour_step3_desc'),
                    side: 'bottom',
                    align: 'start'
                },
                onPrevClick: () => {
                    clearAllFilters();
                    DOM.searchInput.value = 'PAXX12';
                    hadSearchQuery = true;
                    DOM.sortSelect.value = 'relevance';
                    applyFiltersAndRender();
                    driverObj.movePrevious();
                },
                onHighlightStarted: () => {
                    clearAllFilters();
                    window.scrollTo(0, 0);
                    setTimeout(() => {
                        const u1Btn = document.querySelector('#filter-machine button[data-value="U1"]');
                        if (u1Btn && !u1Btn.classList.contains('included')) {
                            simulateClickAnimation(u1Btn, () => u1Btn.click());
                        }
                    }, 400);
                }
            },
            {
                element: '#filter-type button[data-value="FIRMWARE"]',
                popover: {
                    title: t('tour_step4_title'),
                    description: t('tour_step4_desc'),
                    side: 'bottom',
                    align: 'start'
                },
                onHighlightStarted: () => {
                    clearAllFilters();
                    window.scrollTo(0, 0);
                    const u1Btn = document.querySelector('#filter-machine button[data-value="U1"]');
                    if (u1Btn) u1Btn.click();

                    setTimeout(() => {
                        const fwBtn = document.querySelector('#filter-type button[data-value="FIRMWARE"]');
                        if (fwBtn && !fwBtn.classList.contains('included')) {
                            simulateClickAnimation(fwBtn, () => fwBtn.click());
                        }
                    }, 400);
                }
            },
            {
                element: '#filter-machine',
                popover: {
                    title: t('tour_step5_title'),
                    description: t('tour_step5_desc'),
                    side: 'bottom',
                    align: 'start'
                },
                onHighlightStarted: () => {
                    clearAllFilters();
                    window.scrollTo(0, 0);
                    const u1Btn = document.querySelector('#filter-machine button[data-value="U1"]');
                    if (u1Btn) u1Btn.click();
                    const fwBtn = document.querySelector('#filter-type button[data-value="FIRMWARE"]');
                    if (fwBtn) fwBtn.click();

                    const machineBtns = document.querySelectorAll('#filter-machine .filter-btn');
                    let delay = 300;
                    machineBtns.forEach(btn => {
                        if (btn.dataset.value !== 'U1' && !btn.classList.contains('excluded')) {
                            setTimeout(() => {
                                simulateClickAnimation(btn, () => {
                                    btn.click();
                                    setTimeout(() => {
                                        simulateClickAnimation(btn, () => btn.click());
                                    }, 200);
                                });
                            }, delay);
                            delay += 550;
                        }
                    });
                }
            },
            {
                element: '#paxx12-firmware-for-snapmaerk-u1-7',
                popover: {
                    title: t('tour_step5b_title'),
                    description: t('tour_step5b_desc'),
                    side: 'top',
                    align: 'start'
                }
            },
            {
                element: '#paxx12-firmware-for-snapmaerk-u1-7 .favorite-btn',
                popover: {
                    title: t('tour_step6_title'),
                    description: t('tour_step6_desc'),
                    side: 'top',
                    align: 'start'
                },
                onHighlightStarted: () => {
                    setTimeout(() => {
                        const firstStar = document.querySelector('#paxx12-firmware-for-snapmaerk-u1-7 .favorite-btn');
                        if (firstStar && !firstStar.classList.contains('is-active')) {
                            simulateClickAnimation(firstStar, () => firstStar.click());
                        }
                    }, 400);
                }
            },
            {
                element: '#show-favorites',
                popover: {
                    title: t('tour_step6b_title'),
                    description: t('tour_step6b_desc'),
                    side: 'bottom',
                    align: 'start'
                },
                onPrevClick: () => {
                    clearAllFilters();
                    const u1Btn = document.querySelector('#filter-machine button[data-value="U1"]');
                    if (u1Btn) u1Btn.click();
                    const fwBtn = document.querySelector('#filter-type button[data-value="FIRMWARE"]');
                    if (fwBtn) fwBtn.click();
                    driverObj.movePrevious();
                },
                onHighlightStarted: () => {
                    const fwBtn = document.querySelector('#filter-type button[data-value="FIRMWARE"]');
                    if (fwBtn && fwBtn.classList.contains('included')) {
                        clearAllFilters();
                    }
                    setTimeout(() => {
                        if (DOM.showFavoritesBtn.dataset.active !== 'true') {
                            simulateClickAnimation(DOM.showFavoritesBtn, () => DOM.showFavoritesBtn.click());
                        }
                    }, 400);
                }
            },
            {
                element: '#share-view-btn',
                popover: {
                    title: t('tour_step7_title'),
                    description: t('tour_step7_desc'),
                    side: 'bottom',
                    align: 'start'
                },
                onHighlightStarted: () => {
                    setTimeout(() => {
                        if (DOM.shareViewBtn) {
                            simulateClickAnimation(DOM.shareViewBtn, () => DOM.shareViewBtn.click());
                        }
                    }, 400);
                }
            },
            {
                element: '#paxx12-firmware-for-snapmaerk-u1-7 .copy-link-btn',
                popover: {
                    title: t('tour_step8_title'),
                    description: t('tour_step8_desc'),
                    side: 'top',
                    align: 'start'
                },
                onHighlightStarted: () => {
                    setTimeout(() => {
                        const btn = document.querySelector('#paxx12-firmware-for-snapmaerk-u1-7 .copy-link-btn');
                        if (btn) simulateClickAnimation(btn, () => btn.click());
                    }, 400);
                }
            },
            {
                element: '#clear-filters',
                popover: {
                    title: t('tour_step9_title'),
                    description: t('tour_step9_desc'),
                    side: 'bottom',
                    align: 'start'
                },
                onPrevClick: () => {
                    clearAllFilters();
                    if (DOM.showFavoritesBtn && DOM.showFavoritesBtn.dataset.active !== 'true') {
                        DOM.showFavoritesBtn.click();
                    }
                    driverObj.movePrevious();
                },
                onHighlightStarted: () => {
                    setTimeout(() => {
                        if (DOM.clearFiltersBtn) {
                            simulateClickAnimation(DOM.clearFiltersBtn, () => {
                                clearAllFilters();
                                setTimeout(() => window.scrollTo({ top: 0, behavior: 'smooth' }), 2000);
                            });
                        }
                    }, 400);
                }
            }
        ]
    });

    driverObj.drive();
}

// Start application
document.addEventListener('DOMContentLoaded', init);
