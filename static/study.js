/* Render flashcards and send study and import actions to the local app. */
const byId = (id) => document.getElementById(id);
const shuffle = byId("shuffle");
const studyFilter = byId("study-filter");
const editButton = byId("edit-card");
const editor = byId("card-editor");
let originalCards = JSON.parse(byId("initial-cards").textContent);
let cards = originalCards;
let index = 0;
let revealed = false;
let reviewing = false;
let shuffled = false;
let unmasteredOnly = false;
let sourceBusy = false;
let savedSource = byId("source").value;

async function post(path, data) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(result.error || "The request failed. Try again.");
  return result;
}

function showList(id, values) {
  const items = values.map((value) => {
    const item = document.createElement("li");
    item.dir = "auto";
    item.textContent = value;
    return item;
  });
  byId(id).replaceChildren(...items);
  byId(id).hidden = !items.length;
}

function renderCard() {
  const card = cards[index];
  byId("deck").hidden = !card;
  const empty = byId("empty");
  empty.hidden = Boolean(card);
  if (!card) {
    empty.textContent = originalCards.length
      ? "All cards are mastered. Switch to All cards to review them again."
      : "No cards yet. Import a Markdown folder to start.";
  }
  if (studyFilter) {
    byId("card-toolbar").hidden = !originalCards.length;
    studyFilter.textContent = unmasteredOnly ? "Unmastered" : "All cards";
    studyFilter.setAttribute("aria-pressed", String(unmasteredOnly));
    studyFilter.disabled = reviewing;
  }
  byId("position").hidden = !card;
  byId("kind").hidden = !card;
  if (shuffle) {
    shuffle.setAttribute("aria-pressed", String(shuffled));
    shuffle.title = shuffled ? "Random order" : "Original order";
    shuffle.disabled = cards.length < 2 || reviewing;
  }
  if (!card) return;

  if (editButton) editButton.disabled = reviewing || sourceBusy;
  byId("position").textContent = `${index + 1} / ${cards.length}`;
  byId("kind").textContent = card.kind;
  byId("term").textContent = card.term;
  byId("term").lang = card.source_language;
  const translations = card.translations.filter(Boolean);
  showList("translations", translations.length ? translations : ["No translation"]);
  showList("examples", card.examples.filter(Boolean));
  byId("sections").textContent = card.sections.join(" · ");
  byId("sections").hidden = !card.sections.length;
  const progress = card.progress;
  byId("progress").textContent = progress
    ? `${progress.mastered ? "Mastered" : "Needs practice"} · ${progress.review_count} ${progress.review_count === 1 ? "review" : "reviews"}`
    : "Unreviewed";
  byId("answer").hidden = !revealed;
  byId("flip").textContent = revealed ? "Hide answer" : "Show answer";
  byId("flip").setAttribute("aria-expanded", String(revealed));
  byId("previous").disabled = index === 0 || reviewing;
  byId("next").disabled = index === cards.length - 1 || reviewing;
  byId("again").disabled = byId("mastered").disabled = !revealed || reviewing;
}

function setCardOrder(currentId) {
  cards = unmasteredOnly ? originalCards.filter((card) => !card.progress?.mastered) : originalCards;
  if (shuffled) {
    // Start the random sequence at the current card so every other card is reachable with Next.
    const current = cards.find((card) => card.id === currentId);
    cards = cards.filter((card) => card.id !== currentId);
    for (let last = cards.length - 1; last > 0; last--) {
      const random = Math.floor(Math.random() * (last + 1));
      [cards[last], cards[random]] = [cards[random], cards[last]];
    }
    if (current) cards.unshift(current);
  }
  index = Math.max(0, cards.findIndex((card) => card.id === currentId));
  if (cards[index]?.id !== currentId) revealed = false;
}

function flip() {
  if (!cards.length || reviewing) return;
  revealed = !revealed;
  renderCard();
}

function move(offset) {
  const destination = index + offset;
  if (reviewing || destination < 0 || destination >= cards.length) return;
  index = destination;
  revealed = false;
  byId("review-status").textContent = "";
  renderCard();
}

async function review(mastered) {
  const entryId = cards[index].id;
  reviewing = true;
  renderCard();
  try {
    const progress = await post(`/api/review/${encodeURIComponent(entryId)}`, { mastered });
    const card = originalCards.find((item) => item.id === entryId);
    if (card) card.progress = progress;
    if (unmasteredOnly && progress.mastered) {
      // Remove the completed card without reshuffling the remaining deck.
      cards = cards.filter((item) => item.id !== entryId);
      index = Math.max(0, Math.min(index, cards.length - 1));
      revealed = false;
    }
    byId("review-status").textContent = "Review saved.";
  } catch (error) {
    byId("review-status").textContent = error.message;
  } finally {
    reviewing = false;
    renderCard();
  }
}

byId("previous").addEventListener("click", () => move(-1));
byId("next").addEventListener("click", () => move(1));
shuffle?.addEventListener("click", () => {
  shuffled = !shuffled;
  setCardOrder(cards[index].id);
  renderCard();
});
studyFilter?.addEventListener("click", () => {
  unmasteredOnly = !unmasteredOnly;
  setCardOrder(cards[index]?.id);
  renderCard();
});
byId("flip").addEventListener("click", flip);
byId("again").addEventListener("click", () => review(false));
byId("mastered").addEventListener("click", () => review(true));
document.addEventListener("keydown", (event) => {
  if (editor?.open) return;
  if (event.target.closest("input, textarea, select, [contenteditable]")) return;
  if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
    move(event.key === "ArrowLeft" ? -1 : 1);
  } else if (event.key === " " && !event.repeat && !event.target.closest("button, summary, a")) {
    event.preventDefault();
    flip();
  }
});

function addEditorField(containerId, label, value = "") {
  // Separate fields keep a multiline translation or example together.
  const field = document.createElement("textarea");
  field.rows = 2;
  field.dir = "auto";
  field.value = value;
  field.placeholder = label;
  field.setAttribute("aria-label", label);
  byId(containerId).append(field);
  return field;
}

if (editor && editButton) {
  const fields = byId("edit-fields");
  const status = byId("edit-status");
  const termInput = byId("edit-term");
  const readFields = (id) => Array.from(byId(id).querySelectorAll("textarea"), (field) => field.value.trim()).filter(Boolean);

  editButton.addEventListener("click", () => {
    const card = cards[index];
    termInput.value = card.term;
    for (const [id, label, values] of [
      ["edit-translations", "Translation", card.translations],
      ["edit-examples", "Example", card.examples],
    ]) {
      byId(id).replaceChildren();
      (values.length ? values : [""]).forEach((value) => addEditorField(id, label, value));
    }
    status.textContent = "";
    editor.showModal();
    termInput.focus();
  });

  byId("add-translation").addEventListener("click", () => addEditorField("edit-translations", "Translation").focus());
  byId("add-example").addEventListener("click", () => addEditorField("edit-examples", "Example").focus());
  byId("cancel-edit").addEventListener("click", () => editor.close());
  editor.addEventListener("cancel", (event) => {
    if (fields.disabled) event.preventDefault();
  });

  byId("edit-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (fields.disabled) return;
    const card = cards[index];
    fields.disabled = true;
    status.textContent = "Saving card…";
    try {
      const entry = await post(`/api/cards/${encodeURIComponent(card.id)}/edit`, {
        term: termInput.value.trim(),
        translations: readFields("edit-translations"),
        examples: readFields("edit-examples"),
      });
      Object.assign(card, entry);
      revealed = true;
      editor.close();
      byId("review-status").textContent = "Card saved.";
      renderCard();
    } catch (error) {
      status.textContent = error.message;
    } finally {
      fields.disabled = false;
    }
  });
}

async function saveFolder() {
  const result = await post("/api/source", { source_directory: byId("source").value });
  savedSource = result.source_directory;
  byId("source").value = savedSource;
}

async function sourceAction(action) {
  const controls = byId("source-form").querySelectorAll("input, button");
  sourceBusy = true;
  if (editButton) editButton.disabled = true;
  controls.forEach((control) => { control.disabled = true; });
  try {
    await action();
  } catch (error) {
    byId("import-status").textContent = error.message;
  } finally {
    sourceBusy = false;
    if (editButton) editButton.disabled = reviewing;
    controls.forEach((control) => { control.disabled = false; });
  }
}

byId("source-form").addEventListener("submit", (event) => {
  event.preventDefault();
  sourceAction(async () => {
    await saveFolder();
    byId("import-status").textContent = "Folder saved.";
  });
});

byId("import").addEventListener("click", () => sourceAction(async () => {
  if (byId("source").value !== savedSource) await saveFolder();
  byId("import-status").textContent = "Importing Markdown…";
  showList("import-results", []);
  const result = await post("/api/import", {});
  const files = Object.entries(result.results);
  // Keep the current card and any newer review made while the import was running.
  const currentId = cards[index]?.id;
  const currentProgress = new Map(originalCards.map((card) => [card.id, card.progress]));
  originalCards = result.cards.map((card) => {
    const local = currentProgress.get(card.id);
    return local && local.review_count > (card.progress?.review_count ?? 0) ? { ...card, progress: local } : card;
  });
  setCardOrder(currentId);
  renderCard();
  showList("import-results", files.map(([file, status]) => `${file} — ${status}`));
  byId("import-status").textContent = files.length ? "Import finished." : "No Markdown files found.";
}));

renderCard();
