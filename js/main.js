/**
 * Main native ESM entry point for the Awesome Snapmaker List directory.
 *
 * Fetches pre-compiled `data.json` and `locales/*.json`, renders sanitized
 * descriptions via strict DOM fragment parsing, debounces search/limit renders
 * (150 ms) and safe-guarded URL history updates (400 ms), delegates card
 * interactions on `#records-container`, and wires the Submit and Help dialogs.
 */

import {
    FILTER_CATEGORIES,
    getLocalizedIssueTemplateUrl,
    getLocalizedTranslateUrl,
    safeExternalUrl,
    safeImageSrc
} from './config.js';
import { setupHelpModal } from './help-modal.js';
import {
    applyTranslationsDOM,
    createTranslator,
    detectLocale,
    setupLanguageSelector
} from './i18n.js';
import {
    attachCardDelegation,
    copyTextToClipboard,
    createLinkIconSvg,
    renderRecordsList
} from './render.js';
import { compileRecordDescription } from './sanitize.js';
import {
    buildUrlSearch,
    clearFilterState,
    createDebounce,
    createFilterState,
    cycleFilterTag,
    filterAndSortRecords,
    parseUrlState,
    readFavorites,
    safeReplaceHistoryState,
    toggleFavoriteId
} from './state.js';
import { setupSubmitModal } from './submit-modal.js';

const RENDER_DEBOUNCE_MS = 150;
const URL_DEBOUNCE_MS = 400;

let allRecords = [];
let fuse = null;
const translations = {};
let currentLang = 'en';
let projectInfo = null;
let hadSearchQuery = false;

const filterState = createFilterState();

const TAGS = {
    machine: [],
    tool: [],
    type: [],
    official: [],
    difficulty: [],
    cost: [],
    language: []
};

const { t, getTranslatedTag } = createTranslator(translations, () => currentLang);

function queryDom() {
    return {
        title: document.getElementById('site-title'),
        titleLink: document.getElementById('site-title-link'),
        description: document.getElementById('site-description'),
        authorLink: document.getElementById('author-link'),
        repoLink: document.getElementById('repo-link'),
        forumLink: document.getElementById('forum-link'),
        translateLink: document.getElementById('translate-link'),
        langDropdown: document.getElementById('lang-dropdown'),
        themeToggleBtn: document.getElementById('theme-toggle'),
        openSubmitModalBtn: document.getElementById('open-submit-modal'),
        submitModal: document.getElementById('submit-modal'),
        submitModalCloseBtn: document.getElementById('submit-modal-close'),
        submitGithubLink: document.getElementById('submit-github-template-link'),
        submitForm: document.getElementById('submit-resource-form'),
        submitAlert: document.getElementById('submit-alert'),
        submitStatusLive: document.getElementById('submit-status-live'),
        submitSendBtn: document.getElementById('submit-send-btn'),
        submitCancelBtn: document.getElementById('submit-cancel-btn'),
        submitDialogFooter: document.getElementById('submit-dialog-footer'),
        submitUnavailableNotice: document.getElementById('submit-unavailable-notice'),
        submitTurnstileWrapper: document.getElementById('submit-turnstile-wrapper'),
        submitTurnstileContainer: document.getElementById('submit-turnstile-container'),
        submitSuccessPanel: document.getElementById('submit-success-panel'),
        submitSuccessHeading: document.getElementById('submit-success-heading'),
        submitSuccessMessage: document.getElementById('submit-success-message'),
        submitSuccessLink: document.getElementById('submit-success-link'),
        submitAnotherBtn: document.getElementById('submit-another-btn'),
        submitDoneCloseBtn: document.getElementById('submit-done-close-btn'),
        helpTriggerBtn: document.getElementById('tour-btn'),
        helpModal: document.getElementById('help-modal'),
        helpModalCloseBtn: document.getElementById('help-modal-close'),
        helpModalDoneBtn: document.getElementById('help-modal-done'),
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
        jumpTopBtn: document.getElementById('jump-top')
    };
}

let DOM = null;

function commitCurrentUrlState() {
    if (!DOM) return;
    const query = DOM.searchInput.value.trim();
    const sortOrder = !query && DOM.sortSelect.value === 'relevance' ? 'newest' : DOM.sortSelect.value;
    const limitStr = DOM.limitInput.value.trim();
    const showFavorites = Boolean(DOM.showFavoritesBtn && DOM.showFavoritesBtn.dataset.active === 'true');
    const qs = buildUrlSearch({ query, sortOrder, limitStr, showFavorites, filterState });
    const newUrl = window.location.pathname + (qs ? `?${qs}` : '') + window.location.hash;
    safeReplaceHistoryState(newUrl);
}

const debouncedUrlCommit = createDebounce(commitCurrentUrlState, URL_DEBOUNCE_MS);

function applyFiltersAndRender({ immediateUrl = false, skipUrlSchedule = false } = {}) {
    const query = DOM.searchInput.value.trim();
    if (!query && DOM.sortSelect.value === 'relevance') {
        DOM.sortSelect.value = 'newest';
    }
    const sortOrder = DOM.sortSelect.value;
    const limitStr = DOM.limitInput.value.trim();
    const showFavorites = Boolean(DOM.showFavoritesBtn && DOM.showFavoritesBtn.dataset.active === 'true');

    // Cache localStorage favorites once per render pass.
    const favoritesSet = new Set(readFavorites());

    const results = filterAndSortRecords(allRecords, {
        query,
        fuse,
        filterState,
        showFavorites,
        favoritesSet,
        sortOrder,
        limitStr
    });

    if (immediateUrl) {
        debouncedUrlCommit.cancel();
        commitCurrentUrlState();
    } else if (!skipUrlSchedule) {
        debouncedUrlCommit.call();
    }

    renderRecordsList({
        records: results,
        container: DOM.recordsContainer,
        resultCountEl: DOM.resultCount,
        favoritesSet,
        t,
        getTranslatedTag
    });
}

const debouncedRender = createDebounce(() => applyFiltersAndRender({ skipUrlSchedule: true }), RENDER_DEBOUNCE_MS);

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
        DOM.translateLink.href = getLocalizedTranslateUrl(currentLang, projectInfo);
    }

    if (DOM.submitGithubLink) {
        DOM.submitGithubLink.href = getLocalizedIssueTemplateUrl(currentLang, projectInfo);
    }

    const safeHero = safeImageSrc(info.hero_image);
    if (DOM.headerBg && safeHero) {
        DOM.headerBg.style.backgroundImage = `url("${safeHero.replace(/"/g, '%22')}")`;
    }
}

function handleFilterClick(e) {
    e.preventDefault();
    const btn = e.currentTarget;
    const category = btn.dataset.category;
    const value = btn.dataset.value;

    const nextState = cycleFilterTag(filterState, category, value);
    btn.classList.toggle('included', nextState === 'included');
    btn.classList.toggle('excluded', nextState === 'excluded');

    debouncedRender.cancel();
    applyFiltersAndRender({ immediateUrl: false });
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

function setupFilters() {
    createFilterGroup(DOM.filterMachine, 'machine', TAGS.machine);
    createFilterGroup(DOM.filterTool, 'tool', TAGS.tool);
    createFilterGroup(DOM.filterType, 'type', TAGS.type);
    createFilterGroup(DOM.filterOfficial, 'official', TAGS.official);
    createFilterGroup(DOM.filterDifficulty, 'difficulty', TAGS.difficulty);
    createFilterGroup(DOM.filterCost, 'cost', TAGS.cost);
    createFilterGroup(DOM.filterLanguage, 'language', TAGS.language);
}

function setupFuse() {
    if (typeof window.Fuse !== 'function') {
        fuse = null;
        return;
    }
    fuse = new window.Fuse(allRecords, {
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
    });
}

function loadStateFromURL() {
    const parsed = parseUrlState(window.location.search);
    DOM.searchInput.value = parsed.query;
    DOM.sortSelect.value = parsed.sort;
    DOM.limitInput.value = parsed.limit;

    if (parsed.showFavorites && DOM.showFavoritesBtn) {
        DOM.showFavoritesBtn.dataset.active = 'true';
        DOM.showFavoritesBtn.setAttribute('aria-pressed', 'true');
        DOM.showFavoritesBtn.classList.remove('secondary-btn');
        DOM.showFavoritesBtn.classList.add('primary-btn');
    }

    for (const cat of FILTER_CATEGORIES) {
        parsed.filterState.active[cat].forEach(v => filterState.active[cat].add(v));
        parsed.filterState.excluded[cat].forEach(v => filterState.excluded[cat].add(v));
    }

    document.querySelectorAll('.tag-filters button.filter-btn').forEach(btn => {
        const cat = btn.dataset.category;
        const val = btn.dataset.value;
        if (filterState.active[cat] && filterState.active[cat].has(val)) {
            btn.classList.add('included');
        } else if (filterState.excluded[cat] && filterState.excluded[cat].has(val)) {
            btn.classList.add('excluded');
        }
    });
}

function clearAllFilters() {
    debouncedRender.cancel();
    clearFilterState(filterState);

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

    applyFiltersAndRender({ immediateUrl: true });
}

function setupEventListeners() {
    DOM.searchInput.addEventListener('input', () => {
        const hasQuery = Boolean(DOM.searchInput.value.trim());
        if (!hadSearchQuery && hasQuery) {
            DOM.sortSelect.value = 'relevance';
        } else if (hadSearchQuery && !hasQuery && DOM.sortSelect.value === 'relevance') {
            DOM.sortSelect.value = 'newest';
        }
        hadSearchQuery = hasQuery;
        // WHY: Schedule render (150 ms) and URL sync (400 ms) concurrently from the keystroke.
        debouncedRender.call();
        debouncedUrlCommit.call();
    });

    DOM.sortSelect.addEventListener('change', () => {
        debouncedRender.cancel();
        applyFiltersAndRender({ immediateUrl: false });
    });

    DOM.limitInput.addEventListener('input', () => {
        debouncedRender.call();
        debouncedUrlCommit.call();
    });

    DOM.clearFiltersBtn.addEventListener('click', clearAllFilters);

    if (DOM.shareViewBtn) {
        DOM.shareViewBtn.addEventListener('click', () => {
            // Ensure URL reflects latest typed search/limit before copying.
            debouncedRender.flush();
            debouncedUrlCommit.flush();
            const url = window.location.href;
            const originalLabel = t('ui_btn_share', 'Share View');
            copyTextToClipboard(url, () => {
                const originalWidth = DOM.shareViewBtn.style.minWidth;
                DOM.shareViewBtn.style.minWidth = `${DOM.shareViewBtn.offsetWidth}px`;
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
            debouncedRender.cancel();
            applyFiltersAndRender({ immediateUrl: false });
        });
    }

    attachCardDelegation({
        container: DOM.recordsContainer,
        onToggleFavorite: (favBtn) => {
            const id = favBtn.dataset.id;
            if (!id) return;
            const isNowFav = toggleFavoriteId(id);
            favBtn.classList.toggle('is-active', isNowFav);
            favBtn.setAttribute('aria-pressed', String(isNowFav));
        },
        onCopyLink: (copyBtn) => {
            const shareUrl = copyBtn.dataset.link;
            if (!shareUrl) return;
            const defaultLabel = t('ui_aria_copy_link', 'Copy direct share link');
            copyTextToClipboard(shareUrl, () => {
                copyBtn.replaceChildren();
                const check = document.createElement('span');
                check.className = 'copy-link-check';
                check.setAttribute('aria-hidden', 'true');
                check.textContent = '✓';
                copyBtn.setAttribute('aria-label', t('ui_copied', 'Copied!'));
                copyBtn.appendChild(check);
                setTimeout(() => {
                    copyBtn.setAttribute('aria-label', defaultLabel);
                    copyBtn.replaceChildren(createLinkIconSvg(document));
                }, 2000);
            });
        }
    });

    window.addEventListener('scroll', () => {
        const visible = document.body.scrollTop > 300 || document.documentElement.scrollTop > 300;
        DOM.jumpTopBtn.classList.toggle('is-visible', visible);
    }, { passive: true });

    const getScrollBehavior = () =>
        window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth';

    DOM.jumpTopBtn.addEventListener('click', () => {
        window.scrollTo({ top: 0, behavior: getScrollBehavior() });
    });

    if (DOM.themeToggleBtn) {
        let savedTheme = null;
        try {
            savedTheme = localStorage.getItem('theme');
        } catch {
            savedTheme = null;
        }
        if (savedTheme === 'light' || savedTheme === 'dark') {
            document.documentElement.setAttribute('data-theme', savedTheme);
        }

        DOM.themeToggleBtn.addEventListener('click', () => {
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
            try {
                localStorage.setItem('theme', newTheme);
            } catch {
                // Ignore private-browsing storage errors.
            }
        });
    }
}

async function init() {
    DOM = queryDom();

    try {
        const isLocalized = Boolean(document.querySelector('meta[name="is-localized"]'));
        const prefix = isLocalized ? '../' : '';

        currentLang = detectLocale();

        if (currentLang !== 'en' && (window.location.pathname === '/' || window.location.pathname.endsWith('/index.html'))) {
            if (window.location.protocol.startsWith('http')) {
                window.location.href = `/${currentLang}/` + window.location.search + window.location.hash;
                return;
            }
        }

        const requests = [
            fetch(`${prefix}data.json`),
            fetch(`${prefix}locales/en.json`)
        ];
        if (currentLang !== 'en') {
            requests.push(fetch(`${prefix}locales/${currentLang}.json`));
        }

        const [dataResponse, enResponse, targetResponse] = await Promise.all(requests);
        if (!dataResponse.ok) throw new Error('data.json network response was not ok');
        if (!enResponse.ok) throw new Error('locales/en.json network response was not ok');

        const [data, enDict] = await Promise.all([
            dataResponse.json(),
            enResponse.json()
        ]);
        translations.en = enDict || {};

        if (currentLang !== 'en') {
            if (targetResponse && targetResponse.ok) {
                const targetDict = (await targetResponse.json()) || {};
                translations[currentLang] = Object.assign({}, translations.en, targetDict);
            } else {
                translations[currentLang] = translations.en;
            }
        }

        projectInfo = data.project_info || null;

        if (data.allowed_tags) {
            TAGS.machine = data.allowed_tags.machine_type || [];
            TAGS.tool = data.allowed_tags.machine_tool_type || [];
            TAGS.type = data.allowed_tags.record_type || [];
            TAGS.official = data.allowed_tags.official_flag || [];
            TAGS.difficulty = data.allowed_tags.difficulty || [];
            TAGS.cost = data.allowed_tags.cost || [];
            TAGS.language = data.allowed_tags.language || [];
        }

        const sanitizeOpts = {
            isFileProtocol: window.location.protocol === 'file:',
            isLocalized
        };
        allRecords = (data.records || []).map(record => {
            record._descTemplate = compileRecordDescription(record, sanitizeOpts);
            return record;
        });

        setupLanguageSelector(DOM.langDropdown, currentLang, (newLang) => {
            try {
                localStorage.setItem('lang', newLang);
            } catch {
                // Ignore storage errors.
            }
            if (window.location.protocol.startsWith('http')) {
                const targetPath = newLang === 'en' ? '/' : `/${newLang}/`;
                window.location.href = targetPath + window.location.search + window.location.hash;
            } else {
                window.location.reload();
            }
        });

        applyTranslationsDOM(document, t, currentLang);
        setupProjectInfo(projectInfo);
        setupFilters();
        setupSubmitModal({
            DOM,
            TAGS,
            getLang: () => currentLang,
            getProjectInfo: () => projectInfo,
            t,
            getTranslatedTag
        });
        setupHelpModal({
            triggerBtn: DOM.helpTriggerBtn,
            dialogEl: DOM.helpModal,
            closeBtn: DOM.helpModalCloseBtn,
            doneBtn: DOM.helpModalDoneBtn
        });
        setupFuse();

        loadStateFromURL();
        hadSearchQuery = Boolean(DOM.searchInput.value.trim());

        setupEventListeners();
        applyFiltersAndRender({ immediateUrl: true });

        if (window.location.hash) {
            setTimeout(() => {
                let targetId = '';
                try {
                    targetId = decodeURIComponent(window.location.hash.substring(1));
                } catch {
                    return;
                }
                const targetRecord = allRecords.find(r => r.id === targetId);
                if (targetRecord) {
                    clearAllFilters();
                    const element = document.getElementById(targetId);
                    if (element) {
                        const scrollBehavior = window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth';
                        element.scrollIntoView({ behavior: scrollBehavior, block: 'start' });
                        element.classList.add('card-highlight');
                        setTimeout(() => element.classList.remove('card-highlight'), 2000);
                    }
                }
            }, 300);
        }
    } catch (error) {
        console.error('Error loading application data:', error);
        if (DOM && DOM.recordsContainer) {
            DOM.recordsContainer.replaceChildren();
            const errEl = document.createElement('p');
            errEl.className = 'error-state';
            errEl.setAttribute('role', 'alert');
            errEl.textContent = t('ui_load_error', 'Could not load the resource list. Reload the page to try again.');
            DOM.recordsContainer.appendChild(errEl);
        }
    }
}

document.addEventListener('DOMContentLoaded', init);
