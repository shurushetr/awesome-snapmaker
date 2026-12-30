/**
 * Locale detection, translation lookup, and DOM i18n hydration.
 */

import { LOCALE_MANIFEST, LOCALE_MAP, normalizeLocaleCode } from './config.js';

/**
 * Detect active locale from URL path, localStorage, or browser preferences.
 */
export function detectLocale({
    pathname = globalThis.window?.location?.pathname || '/',
    storage = globalThis.localStorage,
    navigatorObj = globalThis.navigator
} = {}) {
    const pathSegments = String(pathname || '/').split('/').filter(Boolean);
    const pathLang = pathSegments.length > 0 ? normalizeLocaleCode(pathSegments[0]) : null;
    if (pathLang) {
        try {
            storage?.setItem('lang', pathLang);
        } catch {
            // Ignore private-browsing storage errors.
        }
        return pathLang;
    }

    let rawSaved = null;
    try {
        rawSaved = storage?.getItem('lang') || null;
    } catch {
        rawSaved = null;
    }
    const savedLang = normalizeLocaleCode(rawSaved);
    if (savedLang) {
        if (rawSaved !== savedLang) {
            try {
                storage?.setItem('lang', savedLang);
            } catch {
                // Ignore storage errors.
            }
        }
        return savedLang;
    }

    const candidates = Array.isArray(navigatorObj?.languages) && navigatorObj.languages.length > 0
        ? navigatorObj.languages
        : [navigatorObj?.language];
    for (const candidate of candidates) {
        const matched = normalizeLocaleCode(candidate);
        if (matched) return matched;
    }
    return 'en';
}

/**
 * Create translation lookup helpers bound to a translations map and active language getter.
 */
export function createTranslator(translations, getLang) {
    function t(key, fallback = '') {
        const lang = getLang();
        const dict = translations[lang] || translations.en || {};
        if (Object.prototype.hasOwnProperty.call(dict, key) && typeof dict[key] === 'string') {
            return dict[key];
        }
        if (translations.en && typeof translations.en[key] === 'string') {
            return translations.en[key];
        }
        return fallback;
    }

    function getTranslatedTag(tag, category) {
        if (category === 'machine' && String(tag).toUpperCase() !== 'UNIVERSAL') {
            return String(tag);
        }
        if (!tag) return '';
        const tagStr = String(tag);
        const key = 'tag_' + tagStr.toLowerCase().replace(/\s+/g, '_');
        return t(key, tagStr);
    }

    return { t, getTranslatedTag };
}

/**
 * Populate the language selector `<select>` and bind navigation on change.
 */
export function setupLanguageSelector(langDropdown, currentLang, onChange) {
    if (!langDropdown) return;
    langDropdown.replaceChildren();
    for (const entry of LOCALE_MANIFEST) {
        const option = langDropdown.ownerDocument.createElement('option');
        option.value = entry.code;
        option.textContent = entry.label;
        langDropdown.appendChild(option);
    }
    langDropdown.value = currentLang;
    langDropdown.addEventListener('change', (e) => {
        const newLang = normalizeLocaleCode(e.target.value) || 'en';
        onChange(newLang);
    });
}

/**
 * Apply translations to `[data-i18n*]` elements and update `<html lang/dir>`.
 */
export function applyTranslationsDOM(doc, t, currentLang) {
    const localeEntry = LOCALE_MAP[currentLang] || LOCALE_MAP.en;
    doc.documentElement.lang = localeEntry.code;
    doc.documentElement.dir = localeEntry.rtl ? 'rtl' : 'ltr';

    doc.querySelectorAll('[data-i18n]').forEach(el => {
        const key = el.getAttribute('data-i18n');
        const val = t(key);
        if (val) el.textContent = val;
    });

    doc.querySelectorAll('[data-i18n-placeholder]').forEach(el => {
        const key = el.getAttribute('data-i18n-placeholder');
        const val = t(key);
        if (val) el.setAttribute('placeholder', val);
    });

    doc.querySelectorAll('[data-i18n-aria-label]').forEach(el => {
        const key = el.getAttribute('data-i18n-aria-label');
        const val = t(key);
        if (val) el.setAttribute('aria-label', val);
    });

    doc.querySelectorAll('[data-i18n-title]').forEach(el => {
        const key = el.getAttribute('data-i18n-title');
        const val = t(key);
        if (val) el.setAttribute('title', val);
    });
}
