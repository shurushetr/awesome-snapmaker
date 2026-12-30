/**
 * XSS-safe DOM rendering for directory cards and delegated card interactions.
 *
 * Uses strict DOM node APIs (zero `innerHTML`) and attaches zero per-card event
 * listeners — favorite and share-link clicks are delegated on `#records-container`.
 */

import { safeExternalUrl } from './config.js';

export function createLinkIconSvg(doc = globalThis.document) {
    const svgNS = 'http://www.w3.org/2000/svg';
    const svg = doc.createElementNS(svgNS, 'svg');
    svg.setAttribute('width', '18');
    svg.setAttribute('height', '18');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('fill', 'none');
    svg.setAttribute('stroke', 'currentColor');
    svg.setAttribute('stroke-width', '2');
    svg.setAttribute('stroke-linecap', 'round');
    svg.setAttribute('stroke-linejoin', 'round');
    svg.setAttribute('aria-hidden', 'true');

    const path1 = doc.createElementNS(svgNS, 'path');
    path1.setAttribute('d', 'M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71');
    const path2 = doc.createElementNS(svgNS, 'path');
    path2.setAttribute('d', 'M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71');

    svg.appendChild(path1);
    svg.appendChild(path2);
    return svg;
}

export function createTagSpan(doc, text, extraClass = '') {
    const span = doc.createElement('span');
    span.className = extraClass ? `tag ${extraClass}` : 'tag';
    span.textContent = text;
    return span;
}

export function copyTextToClipboard(text, onSuccess) {
    if (typeof navigator !== 'undefined' && navigator.clipboard && globalThis.isSecureContext) {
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

/**
 * Render filtered records into `container` with a pre-cached `favoritesSet`.
 */
export function renderRecordsList({
    records,
    container,
    resultCountEl,
    favoritesSet,
    t,
    getTranslatedTag,
    origin = globalThis.window?.location?.origin,
    doc = globalThis.document
}) {
    const resolvedOrigin = origin && origin !== 'null' ? origin : 'https://awesome-sm-list.xyz';
    const itemsFoundTxt = t('ui_items_found', 'items found');
    const itemFoundTxt = t('ui_item_found', 'item found');
    const contentAuthorTxt = t('ui_content_author', 'Content Author:');
    const addedTxt = t('ui_added', 'Added:');
    const viewResourceTxt = t('ui_view_resource', 'View Resource');
    const toggleFavLabel = t('ui_aria_toggle_favorite', 'Toggle favorite');
    const copyLinkLabel = t('ui_aria_copy_link', 'Copy direct share link');

    if (resultCountEl) {
        resultCountEl.textContent = `${records.length} ${records.length !== 1 ? itemsFoundTxt : itemFoundTxt}`;
    }
    container.replaceChildren();

    if (records.length === 0) {
        const emptyEl = doc.createElement('p');
        emptyEl.className = 'empty-state';
        emptyEl.textContent = t('ui_no_results', 'No matching resources found. Try adjusting your search or clearing filters.');
        container.appendChild(emptyEl);
        return;
    }

    const fragment = doc.createDocumentFragment();

    for (const record of records) {
        const card = doc.createElement('article');
        card.className = 'card';
        const rid = String(record.id || '');
        card.id = rid;

        // Card Header
        const header = doc.createElement('div');
        header.className = 'card-header';

        const h3 = doc.createElement('h3');
        h3.className = 'card-title';

        const isFav = favoritesSet.has(rid);
        const favBtn = doc.createElement('button');
        favBtn.type = 'button';
        favBtn.className = isFav ? 'favorite-btn is-active' : 'favorite-btn';
        favBtn.dataset.id = rid;
        favBtn.setAttribute('aria-label', toggleFavLabel);
        favBtn.setAttribute('title', toggleFavLabel);
        favBtn.setAttribute('aria-pressed', String(isFav));
        favBtn.textContent = '★';
        h3.appendChild(favBtn);

        const titleAnchor = doc.createElement('a');
        titleAnchor.href = `#${encodeURIComponent(rid)}`;
        titleAnchor.textContent = String(record.title || '');
        h3.appendChild(titleAnchor);

        const shareUrl = `${resolvedOrigin}/r/${encodeURIComponent(rid)}/`;
        const copyBtn = doc.createElement('button');
        copyBtn.type = 'button';
        copyBtn.className = 'copy-link-btn';
        copyBtn.dataset.link = shareUrl;
        copyBtn.setAttribute('aria-label', copyLinkLabel);
        copyBtn.setAttribute('title', copyLinkLabel);
        copyBtn.appendChild(createLinkIconSvg(doc));
        h3.appendChild(copyBtn);
        header.appendChild(h3);

        // Card Meta (Author + Date)
        const meta = doc.createElement('div');
        meta.className = 'card-meta';
        meta.appendChild(doc.createTextNode(`${contentAuthorTxt} `));

        const safeAuthorUrl = safeExternalUrl(record.author_link);
        const authorName = String(record.author_name || '');
        if (safeAuthorUrl) {
            const authorAnchor = doc.createElement('a');
            authorAnchor.href = safeAuthorUrl;
            authorAnchor.target = '_blank';
            authorAnchor.rel = 'noopener noreferrer';
            authorAnchor.textContent = authorName;
            meta.appendChild(authorAnchor);
        } else {
            meta.appendChild(doc.createTextNode(authorName));
        }

        meta.appendChild(doc.createTextNode(` | ${addedTxt} ${String(record.date_added || '')}`));
        header.appendChild(meta);
        card.appendChild(header);

        // Pre-compiled Sanitized Description
        if (record._descTemplate) {
            const descDiv = doc.createElement('div');
            descDiv.className = 'card-description';
            descDiv.appendChild(record._descTemplate.content.cloneNode(true));
            card.appendChild(descDiv);
        }

        // Card Footer (Tags + Actions)
        const footer = doc.createElement('div');
        footer.className = 'card-footer';

        const tagsDiv = doc.createElement('div');
        tagsDiv.className = 'card-tags';
        const recTags = record.tags || {};

        if (Array.isArray(recTags.machine_type)) {
            recTags.machine_type.forEach(tag => tagsDiv.appendChild(createTagSpan(doc, getTranslatedTag(tag, 'machine'), 'machine')));
        }
        if (Array.isArray(recTags.machine_tool_type)) {
            recTags.machine_tool_type.forEach(tag => tagsDiv.appendChild(createTagSpan(doc, getTranslatedTag(tag, 'tool'), 'tool')));
        }
        if (Array.isArray(recTags.record_type)) {
            recTags.record_type.forEach(tag => tagsDiv.appendChild(createTagSpan(doc, getTranslatedTag(tag, 'type'), 'type')));
        }
        if (Array.isArray(recTags.official_flag)) {
            recTags.official_flag.forEach(tag => {
                const cls = tag === 'UNOFFICIAL' ? 'unofficial' : 'official';
                tagsDiv.appendChild(createTagSpan(doc, getTranslatedTag(tag, 'official'), cls));
            });
        }
        if (record.difficulty && record.difficulty !== 'N/A') {
            tagsDiv.appendChild(createTagSpan(doc, getTranslatedTag(record.difficulty, 'difficulty'), 'difficulty'));
        }
        if (record.cost && record.cost !== 'N/A') {
            tagsDiv.appendChild(createTagSpan(doc, getTranslatedTag(record.cost, 'cost'), 'cost'));
        }
        if (record.language && record.language !== 'N/A') {
            tagsDiv.appendChild(createTagSpan(doc, getTranslatedTag(record.language, 'language'), 'language'));
        }
        if (Array.isArray(recTags.free_tags)) {
            recTags.free_tags.forEach(tag => tagsDiv.appendChild(createTagSpan(doc, String(tag))));
        }

        footer.appendChild(tagsDiv);

        const actionsDiv = doc.createElement('div');
        actionsDiv.className = 'card-actions';

        const safeOrigUrl = safeExternalUrl(record.original_link);
        if (safeOrigUrl) {
            const primaryLink = doc.createElement('a');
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
                const extraLink = doc.createElement('a');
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
    }

    container.appendChild(fragment);
}

/**
 * Attach a single delegated click listener on `#records-container` for favorite & copy actions.
 * @returns {() => void} Cleanup callback to detach listener.
 */
export function attachCardDelegation({ container, onToggleFavorite, onCopyLink }) {
    if (!container) return () => {};

    const handleClick = (event) => {
        const target = event.target;
        if (!target || typeof target.closest !== 'function') return;

        const favBtn = target.closest('.favorite-btn');
        if (favBtn && container.contains(favBtn)) {
            onToggleFavorite(favBtn);
            return;
        }

        const copyBtn = target.closest('.copy-link-btn');
        if (copyBtn && container.contains(copyBtn)) {
            onCopyLink(copyBtn);
        }
    };

    container.addEventListener('click', handleClick);
    return () => container.removeEventListener('click', handleClick);
}
