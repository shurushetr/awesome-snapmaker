/**
 * Non-GitHub Resource Submission `<dialog>` controller (`POST /api/submit`).
 */

import { API_FIELD_TO_DOM, getLocalizedIssueTemplateUrl, safeExternalUrl } from './config.js';

export function parseFreeTags(raw) {
    if (!raw || typeof raw !== 'string' || !raw.trim()) return [];
    return raw.split(',').map(tag => tag.trim()).filter(Boolean);
}

export function setupSubmitModal({ DOM, TAGS, getLang, getProjectInfo, t, getTranslatedTag }) {
    const state = {
        initialized: false,
        submitting: false,
        turnstileSiteKey: '',
        turnstileScriptLoaded: false,
        turnstileWidgetId: null,
        turnstileToken: ''
    };

    if (!DOM.submitModal || !DOM.submitForm) return;
    state.initialized = true;

    function getTurnstileSiteKey() {
        const meta = document.querySelector('meta[name="turnstile-sitekey"]');
        return meta ? (meta.getAttribute('content') || '').trim() : '';
    }

    function getEffectiveTheme() {
        const explicit = document.documentElement.getAttribute('data-theme');
        if (explicit === 'dark' || explicit === 'light') return explicit;
        return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
    }

    function getTurnstileLanguage() {
        const lang = getLang();
        if (lang === 'en-pirate') return 'en';
        if (lang === 'zh-hk') return 'zh-tw';
        return lang;
    }

    function populateCheckboxPillGroup(containerId, fieldName, values, category) {
        const container = document.getElementById(containerId);
        if (!container) return;
        container.replaceChildren();

        values.forEach((val, idx) => {
            const label = document.createElement('label');
            label.className = 'checkbox-pill';
            const input = document.createElement('input');
            input.type = 'checkbox';
            input.name = fieldName;
            input.value = val;
            input.id = `${containerId}-${idx}`;
            const textSpan = document.createElement('span');
            textSpan.textContent = getTranslatedTag(val, category);
            label.appendChild(input);
            label.appendChild(textSpan);
            container.appendChild(label);
        });
    }

    function populateSelectControl(selectId, values, category, includeOptional, defaultValue) {
        const select = document.getElementById(selectId);
        if (!select) return;
        select.replaceChildren();

        if (includeOptional) {
            const blankOpt = document.createElement('option');
            blankOpt.value = '';
            blankOpt.textContent = t('submit_field_select_optional', 'Not specified');
            select.appendChild(blankOpt);
        }

        values.forEach(val => {
            const opt = document.createElement('option');
            opt.value = val;
            opt.textContent = getTranslatedTag(val, category);
            select.appendChild(opt);
        });

        if (defaultValue && values.includes(defaultValue)) {
            select.value = defaultValue;
        } else if (!includeOptional && values.length > 0) {
            select.value = values.includes('EN') ? 'EN' : values[0];
        }
    }

    function setFieldError(apiField, message) {
        const map = API_FIELD_TO_DOM[apiField];
        if (!map) return;

        const errEl = document.getElementById(map.errorId);
        if (errEl) {
            if (message) {
                errEl.textContent = message;
                errEl.hidden = false;
            } else {
                errEl.textContent = '';
                errEl.hidden = true;
            }
        }

        if (map.detailsId && message) {
            const detailsEl = document.getElementById(map.detailsId);
            if (detailsEl) detailsEl.open = true;
        }

        if (map.inputId) {
            const input = document.getElementById(map.inputId);
            if (input) {
                input.setAttribute('aria-invalid', message ? 'true' : 'false');
                const existing = (input.getAttribute('aria-describedby') || '')
                    .split(/\s+/)
                    .filter(id => id && id !== map.errorId);
                if (message) existing.push(map.errorId);
                if (existing.length > 0) {
                    input.setAttribute('aria-describedby', existing.join(' '));
                } else {
                    input.removeAttribute('aria-describedby');
                }
            }
        }

        if (map.fieldsetId) {
            const fs = document.getElementById(map.fieldsetId);
            if (fs) fs.classList.toggle('is-invalid', Boolean(message));
        }
    }

    function clearAllSubmitErrors() {
        Object.keys(API_FIELD_TO_DOM).forEach(field => setFieldError(field, ''));
        if (DOM.submitAlert) {
            DOM.submitAlert.textContent = '';
            DOM.submitAlert.hidden = true;
        }
    }

    function showSubmitAlert(message) {
        if (!DOM.submitAlert) return;
        DOM.submitAlert.textContent = message;
        DOM.submitAlert.hidden = false;
    }

    function focusFieldByKey(apiField) {
        const map = API_FIELD_TO_DOM[apiField];
        if (!map) return;
        if (map.inputId) {
            const el = document.getElementById(map.inputId);
            if (el) {
                el.focus();
                return;
            }
        }
        if (map.fieldsetId) {
            const firstInput = document.querySelector(`#${map.fieldsetId} input`);
            if (firstInput) firstInput.focus();
        }
    }

    function validateSubmitField(apiField) {
        const form = DOM.submitForm;
        if (!form) return true;

        const getVal = id => {
            const el = document.getElementById(id);
            return el ? el.value.trim() : '';
        };

        switch (apiField) {
            case 'title': {
                const v = getVal('submit-title');
                if (v.length < 3 || v.length > 140) {
                    setFieldError('title', t('submit_error_title_len', 'Enter a title between 3 and 140 characters.'));
                    return false;
                }
                setFieldError('title', '');
                return true;
            }
            case 'description': {
                const v = getVal('submit-description');
                if (v.length < 10 || v.length > 500) {
                    setFieldError('description', t('submit_error_desc_len', 'Enter a description between 10 and 500 characters.'));
                    return false;
                }
                setFieldError('description', '');
                return true;
            }
            case 'original_link': {
                const v = getVal('submit-original-link');
                if (!safeExternalUrl(v) || v.length > 500) {
                    setFieldError('original_link', t('submit_error_url', 'Enter a valid public link starting with https:// or http://.'));
                    return false;
                }
                setFieldError('original_link', '');
                return true;
            }
            case 'author_name': {
                const v = getVal('submit-author-name');
                if (v.length < 1 || v.length > 100) {
                    setFieldError('author_name', t('submit_error_author_name', 'Enter the author name (up to 100 characters).'));
                    return false;
                }
                setFieldError('author_name', '');
                return true;
            }
            case 'author_link': {
                const v = getVal('submit-author-link');
                if (v && (!safeExternalUrl(v) || v.length > 500)) {
                    setFieldError('author_link', t('submit_error_url', 'Enter a valid public link starting with https:// or http://.'));
                    return false;
                }
                setFieldError('author_link', '');
                return true;
            }
            case 'machine_model':
            case 'machine_tool_type':
            case 'category': {
                const checked = form.querySelectorAll(`input[name="${apiField}"]:checked`);
                if (checked.length === 0) {
                    setFieldError(apiField, t('submit_field_select_one_hint', 'Select at least one option.'));
                    return false;
                }
                setFieldError(apiField, '');
                return true;
            }
            case 'language': {
                const v = getVal('submit-language');
                if (!v || !TAGS.language.includes(v)) {
                    setFieldError('language', t('submit_field_select_one_hint', 'Select at least one option.'));
                    return false;
                }
                setFieldError('language', '');
                return true;
            }
            case 'free_tags': {
                const tags = parseFreeTags(getVal('submit-free-tags'));
                if (tags.length > 10 || tags.some(tag => tag.length > 40)) {
                    setFieldError('free_tags', t('submit_error_free_tags', 'Enter at most 10 tags, each 40 characters or fewer.'));
                    return false;
                }
                setFieldError('free_tags', '');
                return true;
            }
            case 'extra_button_1_label':
            case 'extra_button_1_link': {
                const lbl = getVal('submit-extra-label');
                const lnk = getVal('submit-extra-link');
                if (!lbl && !lnk) {
                    setFieldError('extra_button_1_label', '');
                    setFieldError('extra_button_1_link', '');
                    return true;
                }
                if ((lbl && !lnk) || (!lbl && lnk)) {
                    const pairMsg = t('submit_error_extra_pair', 'Enter both a button label and URL, or leave both blank.');
                    setFieldError('extra_button_1_label', !lbl ? pairMsg : '');
                    setFieldError('extra_button_1_link', !lnk ? pairMsg : '');
                    return false;
                }
                if (lbl.length > 60) {
                    setFieldError('extra_button_1_label', t('submit_error_extra_pair', 'Enter both a button label and URL, or leave both blank.'));
                    return false;
                }
                if (!safeExternalUrl(lnk) || lnk.length > 500) {
                    setFieldError('extra_button_1_label', '');
                    setFieldError('extra_button_1_link', t('submit_error_url', 'Enter a valid public link starting with https:// or http://.'));
                    return false;
                }
                setFieldError('extra_button_1_label', '');
                setFieldError('extra_button_1_link', '');
                return true;
            }
            default:
                return true;
        }
    }

    function updateDescCounter() {
        const descEl = document.getElementById('submit-description');
        const counterEl = document.getElementById('submit-desc-counter');
        if (descEl && counterEl) {
            counterEl.textContent = `${descEl.value.length} / 500`;
        }
    }

    function resetTurnstileWidget() {
        state.turnstileToken = '';
        if (window.turnstile && state.turnstileWidgetId !== null) {
            try {
                window.turnstile.reset(state.turnstileWidgetId);
            } catch (err) {
                console.warn('Turnstile reset failed:', err);
            }
        }
    }

    function renderTurnstileWidget() {
        if (!state.turnstileSiteKey || !DOM.submitTurnstileContainer || !window.turnstile) return;
        if (state.turnstileWidgetId !== null) {
            resetTurnstileWidget();
            return;
        }
        DOM.submitTurnstileContainer.replaceChildren();
        state.turnstileWidgetId = window.turnstile.render(DOM.submitTurnstileContainer, {
            sitekey: state.turnstileSiteKey,
            action: 'submit-resource',
            theme: getEffectiveTheme(),
            language: getTurnstileLanguage(),
            callback: (token) => {
                state.turnstileToken = token || '';
                setFieldError('turnstileToken', '');
            },
            'expired-callback': () => {
                state.turnstileToken = '';
                setFieldError('turnstileToken', t('submit_turnstile_required', 'Complete the verification check before sending.'));
            },
            'error-callback': () => {
                state.turnstileToken = '';
                setFieldError('turnstileToken', t('submit_turnstile_error', 'Verification check failed to load. Reload or use the GitHub Issue template.'));
            }
        });
    }

    function ensureTurnstileLoaded() {
        if (!state.turnstileSiteKey) return;
        if (window.turnstile) {
            renderTurnstileWidget();
            return;
        }
        if (state.turnstileScriptLoaded) return;
        state.turnstileScriptLoaded = true;

        const script = document.createElement('script');
        script.src = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit';
        script.async = true;
        script.defer = true;
        script.addEventListener('load', () => renderTurnstileWidget());
        script.addEventListener('error', () => {
            state.turnstileScriptLoaded = false;
            setFieldError('turnstileToken', t('submit_turnstile_error', 'Verification check failed to load. Reload or use the GitHub Issue template.'));
        });
        document.head.appendChild(script);
    }

    function configureSubmitAvailability() {
        const siteKey = getTurnstileSiteKey();
        state.turnstileSiteKey = siteKey;
        const isEnabled = Boolean(siteKey);

        if (DOM.submitTurnstileWrapper) {
            DOM.submitTurnstileWrapper.hidden = !isEnabled;
        }
        if (DOM.submitUnavailableNotice) {
            DOM.submitUnavailableNotice.hidden = isEnabled;
        }
        if (DOM.submitSendBtn) {
            DOM.submitSendBtn.disabled = !isEnabled;
            if (!isEnabled) {
                DOM.submitSendBtn.setAttribute('aria-describedby', 'submit-unavailable-notice');
            } else {
                DOM.submitSendBtn.removeAttribute('aria-describedby');
            }
        }
    }

    function resetSubmitModalView() {
        DOM.submitForm.reset();
        DOM.submitForm.hidden = false;
        if (DOM.submitDialogFooter) DOM.submitDialogFooter.hidden = false;
        if (DOM.submitSuccessPanel) DOM.submitSuccessPanel.hidden = true;
        clearAllSubmitErrors();
        updateDescCounter();

        const defaultLangTag = getLang().toUpperCase();
        const langSelect = document.getElementById('submit-language');
        if (langSelect && TAGS.language.includes(defaultLangTag)) {
            langSelect.value = defaultLangTag;
        } else if (langSelect && TAGS.language.includes('EN')) {
            langSelect.value = 'EN';
        }

        configureSubmitAvailability();
        if (state.turnstileSiteKey) {
            ensureTurnstileLoaded();
        }
    }

    function openSubmitModal() {
        if (DOM.submitGithubLink) {
            DOM.submitGithubLink.href = getLocalizedIssueTemplateUrl(getLang(), getProjectInfo());
        }
        configureSubmitAvailability();
        if (state.turnstileSiteKey) {
            ensureTurnstileLoaded();
        }
        if (typeof DOM.submitModal.showModal === 'function') {
            DOM.submitModal.showModal();
        } else {
            DOM.submitModal.setAttribute('open', '');
        }
        const firstInput = document.getElementById('submit-title');
        if (firstInput && !DOM.submitForm.hidden) {
            firstInput.focus();
        }
    }

    function closeSubmitModal() {
        if (typeof DOM.submitModal.close === 'function') {
            DOM.submitModal.close();
        } else {
            DOM.submitModal.removeAttribute('open');
        }
    }

    async function handleSubmitResource(e) {
        e.preventDefault();
        if (state.submitting || !state.turnstileSiteKey) return;

        clearAllSubmitErrors();

        const fieldsToCheck = [
            'title', 'description', 'original_link', 'author_name', 'author_link',
            'machine_model', 'machine_tool_type', 'category', 'language',
            'free_tags', 'extra_button_1_label'
        ];

        let firstInvalid = null;
        fieldsToCheck.forEach(field => {
            if (!validateSubmitField(field) && !firstInvalid) {
                firstInvalid = field;
            }
        });

        if (!state.turnstileToken) {
            setFieldError('turnstileToken', t('submit_turnstile_required', 'Complete the verification check before sending.'));
            if (!firstInvalid) firstInvalid = 'turnstileToken';
        }

        if (firstInvalid) {
            showSubmitAlert(`${t('submit_error_prefix', 'Your submission was not sent.')} ${t('submit_error_fix_fields', 'Check the highlighted fields and try again.')}`);
            focusFieldByKey(firstInvalid);
            return;
        }

        const getVal = id => {
            const el = document.getElementById(id);
            return el ? el.value.trim() : '';
        };
        const getChecked = name =>
            Array.from(DOM.submitForm.querySelectorAll(`input[name="${name}"]:checked`)).map(el => el.value);

        const payload = {
            locale: getLang(),
            turnstileToken: state.turnstileToken,
            website_hp: getVal('submit-website-hp'),
            title: getVal('submit-title'),
            description: getVal('submit-description'),
            original_link: getVal('submit-original-link'),
            author_name: getVal('submit-author-name'),
            official: Boolean(document.getElementById('submit-official')?.checked),
            machine_model: getChecked('machine_model'),
            machine_tool_type: getChecked('machine_tool_type'),
            category: getChecked('category'),
            language: [getVal('submit-language')]
        };

        const authorLink = getVal('submit-author-link');
        if (authorLink) payload.author_link = authorLink;

        const extraLabel = getVal('submit-extra-label');
        const extraLink = getVal('submit-extra-link');
        if (extraLabel) payload.extra_button_1_label = extraLabel;
        if (extraLink) payload.extra_button_1_link = extraLink;

        const difficulty = getVal('submit-difficulty');
        if (difficulty) payload.difficulty = difficulty;

        const cost = getVal('submit-cost');
        if (cost) payload.cost = cost;

        const freeTags = parseFreeTags(getVal('submit-free-tags'));
        if (freeTags.length > 0) payload.free_tags = freeTags;

        state.submitting = true;
        const prevWidth = DOM.submitSendBtn.style.minWidth;
        DOM.submitSendBtn.style.minWidth = DOM.submitSendBtn.offsetWidth + 'px';
        DOM.submitSendBtn.disabled = true;
        DOM.submitSendBtn.setAttribute('aria-busy', 'true');
        DOM.submitSendBtn.textContent = t('submit_btn_sending', 'Sending…');

        try {
            const response = await fetch('/api/submit', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    Accept: 'application/json, application/problem+json'
                },
                body: JSON.stringify(payload)
            });

            let body = null;
            try {
                body = await response.json();
            } catch {
                body = null;
            }

            if (response.status === 201 && body && body.issueUrl && body.issueNumber) {
                const safeIssueUrl = safeExternalUrl(body.issueUrl);
                DOM.submitForm.hidden = true;
                if (DOM.submitDialogFooter) DOM.submitDialogFooter.hidden = true;
                if (DOM.submitSuccessPanel) DOM.submitSuccessPanel.hidden = false;

                const successMsg = t(
                    'submit_success_body',
                    'Your resource has been logged as GitHub Issue #{number}. Track review status at the link below — no GitHub account required.'
                ).replace('{number}', String(body.issueNumber));

                if (DOM.submitSuccessMessage) DOM.submitSuccessMessage.textContent = successMsg;
                if (DOM.submitSuccessLink) {
                    if (safeIssueUrl) {
                        DOM.submitSuccessLink.href = safeIssueUrl;
                        DOM.submitSuccessLink.hidden = false;
                    } else {
                        DOM.submitSuccessLink.hidden = true;
                    }
                }
                if (DOM.submitStatusLive) {
                    DOM.submitStatusLive.textContent = `${t('submit_success_title', 'Resource submitted for review')}. ${successMsg}`;
                }
                if (DOM.submitSuccessHeading) DOM.submitSuccessHeading.focus();
                resetTurnstileWidget();
                return;
            }

            resetTurnstileWidget();
            let firstServerField = null;
            if (body && body.fields && typeof body.fields === 'object') {
                Object.entries(body.fields).forEach(([fieldKey, msg]) => {
                    if (typeof msg === 'string' && Object.hasOwn(API_FIELD_TO_DOM, fieldKey)) {
                        setFieldError(fieldKey, msg);
                        if (!firstServerField) firstServerField = fieldKey;
                    }
                });
            }

            const detailText = (body && typeof body.detail === 'string' && body.detail.trim())
                || (body && typeof body.title === 'string' && body.title.trim())
                || t('submit_error_network', 'Could not reach the submission service. Check your connection and retry, or use the GitHub Issue template.');

            showSubmitAlert(`${t('submit_error_prefix', 'Your submission was not sent.')} ${detailText}`);
            if (firstServerField) focusFieldByKey(firstServerField);
        } catch (err) {
            console.error('Submission request failed:', err);
            resetTurnstileWidget();
            showSubmitAlert(`${t('submit_error_prefix', 'Your submission was not sent.')} ${t('submit_error_network', 'Could not reach the submission service. Check your connection and retry, or use the GitHub Issue template.')}`);
        } finally {
            state.submitting = false;
            DOM.submitSendBtn.removeAttribute('aria-busy');
            DOM.submitSendBtn.textContent = t('submit_btn_send', 'Send Resource for Review');
            DOM.submitSendBtn.style.minWidth = prevWidth;
            configureSubmitAvailability();
        }
    }

    populateCheckboxPillGroup('submit-machine-options', 'machine_model', TAGS.machine, 'machine');
    populateCheckboxPillGroup('submit-tool-options', 'machine_tool_type', TAGS.tool, 'tool');
    populateCheckboxPillGroup('submit-category-options', 'category', TAGS.type, 'type');

    const defaultLangTag = getLang().toUpperCase();
    populateSelectControl('submit-language', TAGS.language, 'language', false, defaultLangTag);
    populateSelectControl('submit-difficulty', TAGS.difficulty, 'difficulty', true, '');
    populateSelectControl('submit-cost', TAGS.cost, 'cost', true, '');

    configureSubmitAvailability();
    updateDescCounter();

    if (DOM.openSubmitModalBtn) DOM.openSubmitModalBtn.addEventListener('click', openSubmitModal);
    if (DOM.submitModalCloseBtn) DOM.submitModalCloseBtn.addEventListener('click', closeSubmitModal);
    if (DOM.submitCancelBtn) DOM.submitCancelBtn.addEventListener('click', closeSubmitModal);
    if (DOM.submitDoneCloseBtn) DOM.submitDoneCloseBtn.addEventListener('click', closeSubmitModal);
    if (DOM.submitAnotherBtn) {
        DOM.submitAnotherBtn.addEventListener('click', () => {
            resetSubmitModalView();
            const titleEl = document.getElementById('submit-title');
            if (titleEl) titleEl.focus();
        });
    }

    DOM.submitModal.addEventListener('close', () => {
        DOM.submitModal.returnValue = '';
    });

    const descEl = document.getElementById('submit-description');
    if (descEl) descEl.addEventListener('input', updateDescCounter);

    const blurFields = [
        ['submit-title', 'title'],
        ['submit-description', 'description'],
        ['submit-original-link', 'original_link'],
        ['submit-author-name', 'author_name'],
        ['submit-author-link', 'author_link'],
        ['submit-free-tags', 'free_tags'],
        ['submit-extra-label', 'extra_button_1_label'],
        ['submit-extra-link', 'extra_button_1_link']
    ];
    blurFields.forEach(([inputId, apiField]) => {
        const el = document.getElementById(inputId);
        if (!el) return;
        let touched = false;
        el.addEventListener('input', () => {
            touched = true;
            if (el.getAttribute('aria-invalid') === 'true') {
                validateSubmitField(apiField);
            }
        });
        el.addEventListener('blur', () => {
            if (touched) validateSubmitField(apiField);
        });
    });

    ['machine_model', 'machine_tool_type', 'category'].forEach(groupName => {
        DOM.submitForm.addEventListener('change', (ev) => {
            if (ev.target && ev.target.name === groupName) {
                validateSubmitField(groupName);
            }
        });
    });

    DOM.submitForm.addEventListener('submit', handleSubmitResource);
}
