/**
 * Pull-only native `<dialog>` Quick Guide controller (`#help-modal`).
 *
 * Replaces the forced 600 ms Driver.js push tour with an opt-in accessible
 * dialog opened strictly when the user selects `#tour-btn`.
 */

export function setupHelpModal({ triggerBtn, dialogEl, closeBtn, doneBtn }) {
    if (!triggerBtn || !dialogEl) return;

    const openDialog = () => {
        if (dialogEl.open) return;
        if (typeof dialogEl.showModal === 'function') {
            dialogEl.showModal();
        } else {
            dialogEl.setAttribute('open', '');
        }
    };

    const closeDialog = () => {
        if (typeof dialogEl.close === 'function') {
            if (dialogEl.open) dialogEl.close();
        } else {
            dialogEl.removeAttribute('open');
        }
    };

    triggerBtn.addEventListener('click', openDialog);
    if (closeBtn) closeBtn.addEventListener('click', closeDialog);
    if (doneBtn) doneBtn.addEventListener('click', closeDialog);

    // Light-dismiss backdrop clicks for browsers without native `closedby="any"` support.
    dialogEl.addEventListener('click', (event) => {
        if (event.target === dialogEl) {
            closeDialog();
        }
    });

    dialogEl.addEventListener('close', () => {
        dialogEl.returnValue = '';
    });
}
