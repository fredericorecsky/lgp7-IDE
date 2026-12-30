// The dialog: a question that needs an answer before anything happens. A title, a message, any content, and
// buttons that close it with their value; Escape closes it with 'cancel'. Made when opened, removed when closed.
// Enter in a one-line field presses the primary button; buttons wrap when they do not fit.

import { element } from '../dom.js';

// buttons: [{ label, value, primary, danger, disabled }]; size: 'small', 'medium' (the default), 'large'.
// onOpen(modal) runs once it shows: modal.buttons[value] is a button, modal.close(value) closes it.
// Returns a promise for the chosen value ('cancel' on Escape).
export function openModal({ title = '', message = '', content = [], buttons, size = 'medium', onOpen }) {
  const form = element('form', { method: 'dialog' });
  if (title) form.append(element('p', { class: 'label modal-title', text: title }));
  if (message) form.append(element('p', { class: 'modal-message', text: message }));
  form.append(...content);
  const byValue = {};
  const row = element('menu', { class: 'modal-buttons' });
  for (const { label, value, primary, danger, disabled } of buttons) {
    const button = element('button', { value, text: label });
    button.className = [primary && 'primary', danger && 'danger'].filter(Boolean).join(' ');
    button.disabled = Boolean(disabled);
    byValue[value] = button;
    row.append(button);
  }
  form.append(row);
  const dialog = element('dialog', { class: `modal modal-${size}` }, form);
  const modal = { dialog, buttons: byValue, close: (value) => dialog.close(value) };
  form.addEventListener('keydown', (event) => {
    if (event.key !== 'Enter' || event.target.tagName !== 'INPUT' || event.target.type === 'checkbox') return;
    event.preventDefault();
    const primary = buttons.find((button) => button.primary);
    if (primary && !byValue[primary.value].disabled) modal.close(primary.value);
  });
  document.body.append(dialog);
  dialog.showModal();
  const closed = new Promise((resolve) => {
    dialog.addEventListener('close', () => {
      dialog.remove();
      resolve(dialog.returnValue || 'cancel');
    }, { once: true });
  });
  onOpen?.(modal);
  return closed;
}

// A question with buttons, answered with the chosen button's value; with many answers the dialog is wider.
export const ask = (message, choices) => openModal({ message, buttons: choices, size: choices.length > 4 ? 'large' : 'medium' });
