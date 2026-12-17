/* Share the card editor and JSON requests across the two study views. */
export async function post(path, data) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(result.error || "The request failed. Try again.");
  return result;
}

export function createCardEditor(dialog) {
  const byId = (id) => dialog.querySelector(`#${id}`);
  const fields = byId("edit-fields");
  const status = byId("edit-status");
  const term = byId("edit-term");
  let cardId;
  let onSave;

  function addField(id, label, value = "") {
    // Each textarea stores one value, including any internal line breaks.
    const field = document.createElement("textarea");
    field.rows = 2;
    field.dir = "auto";
    field.value = value;
    field.placeholder = label;
    field.setAttribute("aria-label", label);
    byId(id).append(field);
    return field;
  }

  function readFields(id) {
    return Array.from(byId(id).querySelectorAll("textarea"), (field) => field.value.trim()).filter(Boolean);
  }

  byId("add-translation").addEventListener("click", () => addField("edit-translations", "Translation").focus());
  byId("add-example").addEventListener("click", () => addField("edit-examples", "Example").focus());
  byId("cancel-edit").addEventListener("click", () => dialog.close());
  dialog.addEventListener("cancel", (event) => {
    if (fields.disabled) event.preventDefault();
  });

  byId("edit-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (fields.disabled) return;
    fields.disabled = true;
    status.textContent = "Saving card…";
    try {
      const entry = await post(`/api/cards/${encodeURIComponent(cardId)}/edit`, {
        term: term.value.trim(),
        translations: readFields("edit-translations"),
        examples: readFields("edit-examples"),
      });
      dialog.close();
      onSave(entry);
    } catch (error) {
      status.textContent = error.message;
    } finally {
      fields.disabled = false;
    }
  });

  return (card, save) => {
    cardId = card.id;
    onSave = save;
    term.value = card.term;
    for (const [id, label, values] of [
      ["edit-translations", "Translation", card.translations],
      ["edit-examples", "Example", card.examples],
    ]) {
      byId(id).replaceChildren();
      (values.length ? values : [""]).forEach((value) => addField(id, label, value));
    }
    status.textContent = "";
    dialog.showModal();
    term.focus();
  };
}
