/**
 * Static configuration, locale manifest, and strict URL/locale helpers.
 */

export const LOCALE_MANIFEST = [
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

export const LOCALE_MAP = Object.assign(
    Object.create(null),
    Object.fromEntries(LOCALE_MANIFEST.map(item => [item.code, item]))
);
export const DEFAULT_REPO_URL = 'https://github.com/shurushetr/awesome-snapmaker';
export const FILTER_CATEGORIES = ['machine', 'tool', 'type', 'official', 'difficulty', 'cost', 'language'];
export const ALLOWED_IMG_CLASSES = new Set(['float-left', 'float-right']);
const CONTROL_OR_BIDI_RE = /[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]/;
const DOT_SEGMENT_RE = /(^|\/)\.(\/|$)/;

export const API_FIELD_TO_DOM = Object.assign(Object.create(null), {
    title: { inputId: 'submit-title', errorId: 'submit-title-error' },
    description: { inputId: 'submit-description', errorId: 'submit-description-error' },
    original_link: { inputId: 'submit-original-link', errorId: 'submit-original-link-error' },
    author_name: { inputId: 'submit-author-name', errorId: 'submit-author-name-error' },
    author_link: { inputId: 'submit-author-link', errorId: 'submit-author-link-error' },
    extra_button_1_label: { inputId: 'submit-extra-label', errorId: 'submit-extra-label-error', detailsId: 'submit-extra-details' },
    extra_button_1_link: { inputId: 'submit-extra-link', errorId: 'submit-extra-link-error', detailsId: 'submit-extra-details' },
    machine_model: { fieldsetId: 'submit-fieldset-machine', errorId: 'submit-machine-error' },
    machine_tool_type: { fieldsetId: 'submit-fieldset-tool', errorId: 'submit-tool-error' },
    category: { fieldsetId: 'submit-fieldset-category', errorId: 'submit-category-error' },
    language: { inputId: 'submit-language', errorId: 'submit-language-error' },
    difficulty: { inputId: 'submit-difficulty', errorId: 'submit-difficulty-error' },
    cost: { inputId: 'submit-cost', errorId: 'submit-cost-error' },
    free_tags: { inputId: 'submit-free-tags', errorId: 'submit-free-tags-error' },
    turnstileToken: { errorId: 'submit-turnstile-error' }
});

/**
 * Validate a public http(s) URL, blocking javascript:, data:, vbscript:, and credentials.
 * @param {unknown} raw
 * @returns {string | null}
 */
export function safeExternalUrl(raw) {
    if (typeof raw !== 'string') return null;
    const trimmed = raw.trim();
    if (!trimmed || CONTROL_OR_BIDI_RE.test(trimmed)) return null;
    try {
        const parsed = new URL(trimmed);
        if (parsed.protocol !== 'https:' && parsed.protocol !== 'http:') return null;
        if (parsed.username || parsed.password) return null;
        return parsed.href;
    } catch {
        return null;
    }
}

/**
 * Validate a Markdown link href (`https:`, `http:`, or plain `mailto:`).
 * @param {unknown} raw
 * @returns {string | null}
 */
export function safeMarkdownHref(raw) {
    if (typeof raw !== 'string') return null;
    const trimmed = raw.trim();
    if (!trimmed || CONTROL_OR_BIDI_RE.test(trimmed)) return null;
    if (/^mailto:[^\s<>]+$/i.test(trimmed)) return trimmed;
    return safeExternalUrl(trimmed);
}

/**
 * Validate an inline image src (local `/images/...` without traversal, or public HTTPS).
 * @param {unknown} raw
 * @param {{ isFileProtocol?: boolean, isLocalized?: boolean }} [options]
 * @returns {string | null}
 */
export function safeImageSrc(raw, options = {}) {
    if (typeof raw !== 'string') return null;
    const trimmed = raw.trim();
    if (!trimmed || CONTROL_OR_BIDI_RE.test(trimmed)) return null;
    if (
        trimmed.startsWith('/images/') &&
        !trimmed.includes('..') &&
        !DOT_SEGMENT_RE.test(trimmed) &&
        !trimmed.includes('\\') &&
        !trimmed.startsWith('//')
    ) {
        if (/[?#%]/.test(trimmed)) return null;
        const isFile = options.isFileProtocol ?? (typeof window !== 'undefined' && window.location?.protocol === 'file:');
        if (isFile) {
            const localized = options.isLocalized ?? Boolean(typeof document !== 'undefined' && document.querySelector('meta[name="is-localized"]'));
            const prefix = localized ? '../' : '';
            return prefix + trimmed.slice(1);
        }
        return trimmed;
    }
    // WHY: Align remote inline images with CSP (`img-src 'self' https: data:`).
    const external = safeExternalUrl(trimmed);
    if (!external) return null;
    try {
        return new URL(external).protocol === 'https:' ? external : null;
    } catch {
        return null;
    }
}

/**
 * Normalize a BCP-47 locale tag to a lowercase manifest code, or null if unsupported.
 * @param {unknown} raw
 * @returns {string | null}
 */
export function normalizeLocaleCode(raw) {
    if (!raw || typeof raw !== 'string') return null;
    const lower = raw.trim().toLowerCase().replace(/_/g, '-');
    if (Object.hasOwn(LOCALE_MAP, lower)) return lower;
    if (lower === 'zh-tw' || lower === 'zh-mo' || lower.startsWith('zh-hant')) return 'zh-hk';
    if (lower === 'zh' || lower === 'zh-sg' || lower.startsWith('zh-hans')) return 'zh-cn';
    const base = lower.split('-')[0];
    if (Object.hasOwn(LOCALE_MAP, base)) return base;
    return null;
}

export function getRepoBaseUrl(projectInfo) {
    const candidate = projectInfo && projectInfo.repo_url ? safeExternalUrl(projectInfo.repo_url) : null;
    const base = candidate || DEFAULT_REPO_URL;
    return base.endsWith('/') ? base.slice(0, -1) : base;
}

export function getLocalizedIssueTemplateUrl(currentLang, projectInfo) {
    const localeEntry = LOCALE_MAP[currentLang] || LOCALE_MAP.en;
    return `${getRepoBaseUrl(projectInfo)}/issues/new?template=${localeEntry.template}`;
}

export function getLocalizedTranslateUrl(currentLang, projectInfo) {
    const localeEntry = LOCALE_MAP[currentLang] || LOCALE_MAP.en;
    return `${getRepoBaseUrl(projectInfo)}/blob/main/locales/${localeEntry.code}.yml`;
}
