/**
 * Progressive enhancement for Cloud To-Do:
 * 1. Syncs ARIA validation states with CSS :user-invalid after interaction.
 * 2. Enhances delete forms with a native <dialog> confirmation prompt.
 */

(() => {
  'use strict';

  // --- 1. Accessible :user-invalid ARIA synchronization ---
  const linkError = (el, shown) => {
    const errorId = el.dataset.error;
    if (!errorId) return;
    const ids = (el.getAttribute('aria-describedby') || '')
      .split(/\s+/)
      .filter((id) => id && id !== errorId);
    if (shown) ids.push(errorId);
    if (ids.length) el.setAttribute('aria-describedby', ids.join(' '));
    else el.removeAttribute('aria-describedby');
  };

  const announcer = document.createElement('div');
  announcer.setAttribute('aria-live', 'polite');
  announcer.classList.add('visually-hidden');
  document.body.append(announcer);

  let announceTimer;
  const flagged = new WeakSet();

  const syncAria = (el, announce = false) => {
    if (!el || !el.matches?.('input, select, textarea')) return;
    if (!el.dataset.error) return;

    let isInvalid = false;
    try {
      isInvalid = el.matches(':user-invalid');
    } catch {
      return;
    }

    if (isInvalid) {
      el.setAttribute('aria-invalid', 'true');
      linkError(el, true);
      flagged.add(el);

      if (announce) {
        const errorEl = document.getElementById(el.dataset.error);
        if (errorEl) {
          clearTimeout(announceTimer);
          announcer.textContent = '';
          announceTimer = setTimeout(() => {
            announcer.textContent = errorEl.textContent.trim();
          }, 300);
        }
      }
    } else if (flagged.has(el) || el.getAttribute('aria-invalid') !== 'true') {
      el.setAttribute('aria-invalid', 'false');
      linkError(el, false);
      flagged.delete(el);
    }
  };

  document.querySelectorAll('input[data-error], select[data-error]').forEach((el) => {
    if (!el.hasAttribute('aria-invalid')) {
      el.setAttribute('aria-invalid', 'false');
    }
  });

  document.addEventListener('blur', (e) => syncAria(e.target, true), true);
  document.addEventListener('change', (e) => syncAria(e.target, true), true);
  document.addEventListener('input', (e) => {
    if (e.target?.hasAttribute?.('aria-invalid')) {
      syncAria(e.target, false);
    }
  });

  // --- 2. Native <dialog> confirmation for Delete Task forms ---
  const dialog = document.getElementById('delete-dialog');
  const taskNameSlot = document.getElementById('delete-dialog-task-name');
  const cancelBtn = document.getElementById('delete-cancel-btn');
  const confirmBtn = document.getElementById('delete-confirm-btn');

  if (dialog && typeof dialog.showModal === 'function' && cancelBtn && confirmBtn) {
    let pendingForm = null;

    document.addEventListener('submit', (event) => {
      const form = event.target;
      if (!form || !form.classList?.contains('js-delete-form')) return;
      if (form.dataset.confirmed === 'true') return;

      event.preventDefault();
      pendingForm = form;
      taskNameSlot.textContent = `"${form.dataset.taskTitle || 'this task'}"`;
      dialog.showModal();
      cancelBtn.focus();
    });

    cancelBtn.addEventListener('click', () => {
      pendingForm = null;
      dialog.close();
    });

    confirmBtn.addEventListener('click', () => {
      if (!pendingForm) {
        dialog.close();
        return;
      }
      const targetForm = pendingForm;
      pendingForm = null;
      targetForm.dataset.confirmed = 'true';
      dialog.close();
      targetForm.submit();
    });

    dialog.addEventListener('cancel', () => {
      pendingForm = null;
    });
  }
})();
