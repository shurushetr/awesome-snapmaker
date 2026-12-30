/**
 * Pure filtering, sorting, URL state, favorites persistence, and debounce utilities.
 */

import { FILTER_CATEGORIES } from './config.js';

/**
 * Create a debounced function controller with `call`, `flush`, and `cancel`.
 * @param {(...args: any[]) => void} fn
 * @param {number} delayMs
 */
export function createDebounce(fn, delayMs) {
    let timerId = null;
    let pendingArgs = null;

    return {
        call(...args) {
            pendingArgs = args;
            if (timerId !== null) {
                clearTimeout(timerId);
            }
            timerId = setTimeout(() => {
                timerId = null;
                const argsToRun = pendingArgs;
                pendingArgs = null;
                fn(...(argsToRun || []));
            }, delayMs);
        },
        flush() {
            if (timerId === null) return;
            clearTimeout(timerId);
            timerId = null;
            const argsToRun = pendingArgs;
            pendingArgs = null;
            fn(...(argsToRun || []));
        },
        cancel() {
            if (timerId !== null) {
                clearTimeout(timerId);
                timerId = null;
            }
            pendingArgs = null;
        }
    };
}

/**
 * Guard `history.replaceState` against Safari's 100-calls-per-30s `SecurityError` cap.
 * @param {string} url
 * @param {Pick<History, 'replaceState'> | null | undefined} [historyObj]
 * @returns {boolean}
 */
export function safeReplaceHistoryState(url, historyObj = globalThis.history) {
    if (!historyObj || typeof historyObj.replaceState !== 'function') return false;
    try {
        historyObj.replaceState(null, '', url);
        return true;
    } catch {
        return false;
    }
}

export function createFilterState() {
    const active = {};
    const excluded = {};
    for (const cat of FILTER_CATEGORIES) {
        active[cat] = new Set();
        excluded[cat] = new Set();
    }
    return { active, excluded };
}

/**
 * Cycle a tag through: none -> included -> excluded -> none.
 * @returns {'included' | 'excluded' | 'none'}
 */
export function cycleFilterTag(filterState, category, value) {
    const inc = filterState.active[category];
    const exc = filterState.excluded[category];
    if (!inc || !exc) return 'none';

    if (inc.has(value)) {
        inc.delete(value);
        exc.add(value);
        return 'excluded';
    }
    if (exc.has(value)) {
        exc.delete(value);
        return 'none';
    }
    inc.add(value);
    return 'included';
}

export function clearFilterState(filterState) {
    for (const cat of FILTER_CATEGORIES) {
        filterState.active[cat].clear();
        filterState.excluded[cat].clear();
    }
}

export function readFavorites(storage = globalThis.localStorage) {
    if (!storage) return [];
    try {
        const parsed = JSON.parse(storage.getItem('favorites') || '[]');
        return Array.isArray(parsed) ? parsed.map(String) : [];
    } catch {
        return [];
    }
}

export function writeFavorites(ids, storage = globalThis.localStorage) {
    if (!storage) return false;
    try {
        storage.setItem('favorites', JSON.stringify(ids));
        return true;
    } catch {
        return false;
    }
}

/**
 * Toggle a record ID in localStorage favorites and return the new active boolean.
 * @param {string} id
 * @param {Storage | null | undefined} [storage]
 * @returns {boolean}
 */
export function toggleFavoriteId(id, storage = globalThis.localStorage) {
    const current = readFavorites(storage);
    const exists = current.includes(id);
    const next = exists ? current.filter(item => item !== id) : [...current, id];
    writeFavorites(next, storage);
    return !exists;
}

function fallbackSubstringSearch(records, query) {
    const tokens = query.toLowerCase().split(/\s+/).filter(Boolean);
    if (tokens.length === 0) return [...records];
    return records.filter(rec => {
        const recTags = rec.tags || {};
        const haystack = [
            rec.title,
            rec.description,
            rec.author_name,
            rec.difficulty,
            rec.cost,
            rec.language,
            ...(Array.isArray(recTags.machine_type) ? recTags.machine_type : []),
            ...(Array.isArray(recTags.machine_tool_type) ? recTags.machine_tool_type : []),
            ...(Array.isArray(recTags.record_type) ? recTags.record_type : []),
            ...(Array.isArray(recTags.official_flag) ? recTags.official_flag : []),
            ...(Array.isArray(recTags.free_tags) ? recTags.free_tags : []),
            ...(Array.isArray(rec.extra_buttons) ? rec.extra_buttons.flatMap(b => [b?.label, b?.link]) : [])
        ]
            .filter(Boolean)
            .join(' ')
            .toLowerCase();
        return tokens.every(tok => haystack.includes(tok));
    });
}

/**
 * Pure filter, search, sort, and slice pipeline for directory records.
 */
export function filterAndSortRecords(records, {
    query = '',
    fuse = null,
    filterState,
    showFavorites = false,
    favoritesSet = null,
    sortOrder = 'newest',
    limitStr = ''
}) {
    const trimmedQuery = String(query || '').trim();
    let results;

    if (trimmedQuery) {
        if (fuse && typeof fuse.search === 'function') {
            results = fuse.search(trimmedQuery).map(result => result.item);
        } else {
            results = fallbackSubstringSearch(records, trimmedQuery);
        }
    } else {
        results = [...records];
    }

    const active = filterState.active;
    const excluded = filterState.excluded;

    const hasExcludedList = (recordTags, excludedSet) =>
        excludedSet.size > 0 && Array.isArray(recordTags) && recordTags.some(tag => excludedSet.has(tag));
    const hasExcludedScalar = (recordVal, excludedSet) =>
        excludedSet.size > 0 && Boolean(recordVal) && excludedSet.has(recordVal);

    results = results.filter(record => {
        const recTags = record.tags || {};

        if (
            hasExcludedList(recTags.machine_type, excluded.machine) ||
            hasExcludedList(recTags.machine_tool_type, excluded.tool) ||
            hasExcludedList(recTags.record_type, excluded.type) ||
            hasExcludedList(recTags.official_flag, excluded.official) ||
            hasExcludedScalar(record.difficulty, excluded.difficulty) ||
            hasExcludedScalar(record.cost, excluded.cost) ||
            hasExcludedScalar(record.language, excluded.language)
        ) {
            return false;
        }

        if (showFavorites && favoritesSet && !favoritesSet.has(record.id)) {
            return false;
        }

        const machineMatch = active.machine.size === 0 ||
            (Array.isArray(recTags.machine_type) && recTags.machine_type.some(m => active.machine.has(m)));
        const toolMatch = active.tool.size === 0 ||
            (Array.isArray(recTags.machine_tool_type) && recTags.machine_tool_type.some(tl => active.tool.has(tl)));
        const typeMatch = active.type.size === 0 ||
            (Array.isArray(recTags.record_type) && recTags.record_type.some(ty => active.type.has(ty)));
        const officialMatch = active.official.size === 0 ||
            (Array.isArray(recTags.official_flag) && recTags.official_flag.some(of => active.official.has(of)));
        const diffMatch = active.difficulty.size === 0 ||
            (Boolean(record.difficulty) && active.difficulty.has(record.difficulty));
        const costMatch = active.cost.size === 0 ||
            (Boolean(record.cost) && active.cost.has(record.cost));
        const languageMatch = active.language.size === 0 ||
            (Boolean(record.language) && active.language.has(record.language));

        return machineMatch && toolMatch && typeMatch && officialMatch && diffMatch && costMatch && languageMatch;
    });

    if (sortOrder !== 'relevance') {
        results.sort((a, b) => {
            const dateA = new Date(a.date_added || 0).getTime();
            const dateB = new Date(b.date_added || 0).getTime();
            return sortOrder === 'newest' ? dateB - dateA : dateA - dateB;
        });
    }

    const parsedLimit = Number.parseInt(String(limitStr || '').trim(), 10);
    if (!Number.isNaN(parsedLimit) && parsedLimit > 0) {
        results = results.slice(0, parsedLimit);
    }

    return results;
}

/**
 * Parse URL query parameters into structured directory filter state.
 * @param {string} searchString
 */
export function parseUrlState(searchString) {
    const params = new URLSearchParams(searchString || '');
    const query = params.get('q') || '';
    const rawSort = params.get('sort');
    let sort = 'newest';
    if (rawSort && ['relevance', 'newest', 'oldest'].includes(rawSort)) {
        sort = rawSort;
    } else if (query.trim()) {
        sort = 'relevance';
    }

    const limit = params.get('limit') || '';
    const showFavorites = params.get('fav') === 'true';
    const filterState = createFilterState();

    for (const cat of FILTER_CATEGORIES) {
        if (params.has(`inc_${cat}`)) {
            params.get(`inc_${cat}`).split('|').filter(Boolean).forEach(v => filterState.active[cat].add(v));
        }
        if (params.has(`exc_${cat}`)) {
            params.get(`exc_${cat}`).split('|').filter(Boolean).forEach(v => filterState.excluded[cat].add(v));
        }
    }

    return { query, sort, limit, showFavorites, filterState };
}

/**
 * Serialize active directory state to a query string (without leading `?`).
 */
export function buildUrlSearch({ query, sortOrder, limitStr, showFavorites, filterState }) {
    const params = new URLSearchParams();
    if (query) params.set('q', query);
    if (sortOrder && sortOrder !== 'newest') params.set('sort', sortOrder);
    if (limitStr) params.set('limit', limitStr);
    if (showFavorites) params.set('fav', 'true');

    for (const cat of FILTER_CATEGORIES) {
        if (filterState.active[cat].size > 0) {
            params.set(`inc_${cat}`, Array.from(filterState.active[cat]).join('|'));
        }
        if (filterState.excluded[cat].size > 0) {
            params.set(`exc_${cat}`, Array.from(filterState.excluded[cat]).join('|'));
        }
    }

    return params.toString();
}
