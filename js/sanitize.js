/**
 * Defense-in-depth strict DOM fragment parser for pre-compiled `description_html`.
 *
 * Parses HTML inside an inert `DOMParser` document and rebuilds only explicitly
 * allow-listed tags and attributes into a clean `DocumentFragment` using DOM
 * node APIs (zero `innerHTML`, `outerHTML`, `insertAdjacentHTML`, or `document.write`).
 */

import { ALLOWED_IMG_CLASSES, safeImageSrc, safeMarkdownHref } from './config.js';

export const ALLOWED_TAGS = new Set([
    'p', 'br', 'strong', 'em', 'b', 'i', 'code', 'pre',
    'ul', 'ol', 'li', 'a', 'img', 'blockquote',
    'figure', 'div', 'table', 'thead', 'tbody', 'tr', 'th', 'td',
    'h1', 'h2', 'h3', 'h4', 'h5', 'h6'
]);

export const STRIP_SUBTREE_TAGS = new Set([
    'script', 'style', 'iframe', 'object', 'embed', 'svg', 'math',
    'template', 'noscript', 'form', 'input', 'textarea', 'select',
    'button', 'link', 'meta', 'base'
]);

const DIM_RE = /^[0-9]{1,4}$/;
const NODE_ELEMENT = 1;
const NODE_TEXT = 3;

function cloneSafeNodes(sourceParent, targetParent, doc, options) {
    const children = sourceParent?.childNodes || [];
    for (let i = 0; i < children.length; i += 1) {
        const node = children[i];
        if (!node) continue;

        if (node.nodeType === NODE_TEXT) {
            targetParent.appendChild(doc.createTextNode(node.nodeValue || ''));
            continue;
        }

        if (node.nodeType !== NODE_ELEMENT) continue;

        const tag = String(node.tagName || '').toLowerCase();
        if (!tag || STRIP_SUBTREE_TAGS.has(tag)) {
            continue;
        }

        if (!ALLOWED_TAGS.has(tag)) {
            // Unwrap unknown non-dangerous wrapper elements while keeping their safe text/children.
            cloneSafeNodes(node, targetParent, doc, options);
            continue;
        }

        if (tag === 'img') {
            const cleanSrc = safeImageSrc(node.getAttribute('src'), options);
            if (!cleanSrc) continue;

            const img = doc.createElement('img');
            img.setAttribute('src', cleanSrc);
            img.setAttribute('alt', String(node.getAttribute('alt') || ''));

            const rawClass = String(node.getAttribute('class') || '');
            const keptClasses = rawClass
                .split(/\s+/)
                .filter(cls => ALLOWED_IMG_CLASSES.has(cls));
            if (keptClasses.length > 0) {
                img.setAttribute('class', keptClasses.join(' '));
            }

            for (const dim of ['width', 'height']) {
                const val = String(node.getAttribute(dim) || '').trim();
                if (DIM_RE.test(val)) {
                    img.setAttribute(dim, val);
                }
            }

            img.setAttribute('loading', 'lazy');
            img.setAttribute('decoding', 'async');
            targetParent.appendChild(img);
            continue;
        }

        const el = doc.createElement(tag);

        if (tag === 'a') {
            const cleanHref = safeMarkdownHref(node.getAttribute('href'));
            if (cleanHref) {
                el.setAttribute('href', cleanHref);
                el.setAttribute('target', '_blank');
                el.setAttribute('rel', 'noopener noreferrer');
            }
        } else if (tag === 'div') {
            const classes = String(node.getAttribute('class') || '').split(/\s+/);
            if (classes.includes('table-scroll')) {
                el.setAttribute('class', 'table-scroll');
                if (node.getAttribute('tabindex') === '0') {
                    el.setAttribute('tabindex', '0');
                }
                if (node.getAttribute('role') === 'region') {
                    el.setAttribute('role', 'region');
                }
                const ariaLabel = String(node.getAttribute('aria-label') || '').trim();
                if (ariaLabel) {
                    el.setAttribute('aria-label', ariaLabel.slice(0, 120));
                }
            }
        } else if (tag === 'figure') {
            const classes = String(node.getAttribute('class') || '').split(/\s+/);
            if (classes.includes('record-media')) {
                el.setAttribute('class', 'record-media');
            }
        }

        cloneSafeNodes(node, el, doc, options);
        targetParent.appendChild(el);
    }
}

/**
 * Parse pre-compiled HTML into an allow-listed `DocumentFragment`, failing closed
 * to a plain-text `<p>` if `DOMParser` is unavailable or `htmlString` is empty.
 *
 * @param {string | null | undefined} htmlString
 * @param {string} [fallbackText]
 * @param {{ doc?: Document, DOMParserClass?: typeof DOMParser, isFileProtocol?: boolean, isLocalized?: boolean }} [options]
 * @returns {DocumentFragment}
 */
export function parseSafeHtmlFragment(htmlString, fallbackText = '', options = {}) {
    const doc = options.doc || globalThis.document;
    const fragment = doc.createDocumentFragment();

    const ParserClass = options.DOMParserClass || globalThis.DOMParser;
    if (typeof htmlString === 'string' && htmlString.trim() && typeof ParserClass === 'function') {
        try {
            const parsed = new ParserClass().parseFromString(htmlString, 'text/html');
            if (parsed && parsed.body) {
                cloneSafeNodes(parsed.body, fragment, doc, options);
                return fragment;
            }
        } catch {
            // Fall through to fail-closed plain text rendering.
        }
    }

    if (typeof fallbackText === 'string' && fallbackText.trim()) {
        const p = doc.createElement('p');
        p.textContent = fallbackText;
        fragment.appendChild(p);
    }
    return fragment;
}

/**
 * Pre-compile a record's description into a reusable `<template>` node once at load.
 * @param {{ description_html?: string, description?: string }} record
 * @param {{ doc?: Document, DOMParserClass?: typeof DOMParser, isFileProtocol?: boolean, isLocalized?: boolean }} [options]
 * @returns {HTMLTemplateElement | null}
 */
export function compileRecordDescription(record, options = {}) {
    if (!record) return null;
    const htmlStr = typeof record.description_html === 'string' ? record.description_html : '';
    const rawDesc = typeof record.description === 'string' ? record.description : '';
    if (!htmlStr.trim() && !rawDesc.trim()) return null;

    const doc = options.doc || globalThis.document;
    const tpl = doc.createElement('template');
    const frag = parseSafeHtmlFragment(htmlStr, rawDesc, options);
    tpl.content.appendChild(frag);
    return tpl;
}
