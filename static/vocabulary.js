/* Filter and edit the saved vocabulary table. */
import { post } from "./card-editor.js";

const search = document.getElementById("vocabulary-search");
const mastery = document.getElementById("mastery-filter");

if (search && mastery) {
  const rows = Array.from(document.querySelectorAll(".vocabulary-table tbody tr[data-card-id]"));
  const count = document.getElementById("vocabulary-count");
  const empty = document.getElementById("vocabulary-no-results");
  const status = document.getElementById("vocabulary-status");
  let discardActiveEdit;

  // Dismiss the current draft before another cell handles the same click.
  document.addEventListener("click", (event) => discardActiveEdit?.(event.target), true);

  function filterRows() {
    const query = search.value.trim().toLowerCase();
    let visible = 0;
    for (const row of rows) {
      // Read the rendered cells so edits are immediately searchable.
      const text = Array.from(row.querySelectorAll(".cell-value"), (value) => value.textContent).join(" ").toLowerCase();
      row.hidden = !text.includes(query) || (mastery.value !== "all" && row.dataset.mastery !== mastery.value);
      if (!row.hidden) visible++;
    }
    count.textContent = `${visible} / ${rows.length} entries`;
    empty.hidden = visible > 0;
  }

  search.addEventListener("input", filterRows);
  mastery.addEventListener("change", filterRows);

  function renderValues(button, values) {
    button.replaceChildren();
    for (const value of values) {
      const item = document.createElement("span");
      item.className = "cell-value";
      item.dir = "auto";
      item.textContent = value;
      button.append(item);
    }
    if (!values.length) {
      const emptyValue = document.createElement("span");
      emptyValue.className = "muted";
      emptyValue.textContent = "—";
      button.append(emptyValue);
    }
  }

  function actionButton(text, type = "button") {
    const button = document.createElement("button");
    button.type = type;
    button.textContent = text;
    return button;
  }

  function editCell(button, row) {
    if (discardActiveEdit && !discardActiveEdit()) return;
    const field = button.dataset.field;
    const single = field === "term";
    const form = document.createElement("form");
    form.className = "cell-editor";
    const inputs = document.createElement("div");
    const actions = document.createElement("div");
    actions.className = "cell-editor-actions";
    const values = Array.from(button.querySelectorAll(".cell-value"), (cell) => cell.textContent);
    const label = field === "term" ? "Word" : field === "examples" ? "Example" : "Meaning";
    const path = `/api/cards/${encodeURIComponent(row.dataset.cardId)}/edit`;

    function addInput(value = "") {
      const input = document.createElement(single ? "input" : "textarea");
      if (single) input.required = true;
      else input.rows = 2;
      input.value = value;
      input.dir = "auto";
      input.setAttribute("aria-label", label);
      inputs.append(input);
      return input;
    }

    function close(restoreFocus = true) {
      form.remove();
      button.hidden = false;
      discardActiveEdit = undefined;
      if (restoreFocus) button.focus();
    }

    (values.length ? values : [""]).forEach((value) => addInput(value));
    if (!single) {
      const add = actionButton(`Add ${label.toLowerCase()}`);
      add.addEventListener("click", () => addInput().focus());
      actions.append(add);
    }
    const save = actionButton("Save", "submit");
    save.className = "primary";
    const cancel = actionButton("Cancel");
    cancel.addEventListener("click", () => close());
    actions.append(save, cancel);
    const errorStatus = document.createElement("p");
    errorStatus.className = "status";
    errorStatus.setAttribute("role", "status");
    form.append(inputs, actions, errorStatus);
    button.hidden = true;
    button.after(form);
    // A different cell discards the draft. An explicit save can finish first.
    discardActiveEdit = (target) => {
      if (target && form.contains(target)) return true;
      if (save.disabled) return false;
      close(false);
      return true;
    };
    inputs.firstElementChild.focus();

    form.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && !save.disabled) {
        event.preventDefault();
        close();
      } else if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
        event.preventDefault();
        form.requestSubmit();
      }
    });
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (save.disabled) return;
      const edited = Array.from(inputs.children, (input) => input.value.trim());
      const controls = form.querySelectorAll("input, textarea, button");
      controls.forEach((control) => { control.disabled = true; });
      errorStatus.textContent = "Saving…";
      try {
        // Submit only the open field so another cell's saved edits are preserved.
        const entry = await post(path, { [field]: single ? edited[0] : edited.filter(Boolean) });
        renderValues(button, single ? [entry.term] : entry[field]);
        close();
        filterRows();
        if (row.hidden) search.focus();
      } catch (error) {
        errorStatus.textContent = error.message;
      } finally {
        controls.forEach((control) => { control.disabled = false; });
      }
    });
  }

  for (const row of rows) {
    for (const button of row.querySelectorAll("button[data-field]")) {
      button.addEventListener("click", () => editCell(button, row));
    }
    const menu = row.querySelector(".mastery-label");
    menu.addEventListener("focus", () => discardActiveEdit?.());
    menu.addEventListener("change", async () => {
      const selection = menu.value;
      menu.disabled = true;
      status.textContent = "";
      try {
        const path = `/api/cards/${encodeURIComponent(row.dataset.cardId)}/mastery`;
        await post(path, { mastered: selection === "mastered" });
        menu.classList.replace(row.dataset.mastery, selection);
        row.dataset.mastery = selection;
        menu.querySelector('[value="unreviewed"]')?.remove();
        filterRows();
        if (row.hidden) search.focus();
      } catch (error) {
        menu.value = row.dataset.mastery;
        status.textContent = error.message;
      } finally {
        menu.disabled = false;
      }
    });
  }
}
