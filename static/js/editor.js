const titleInput = document.getElementById("title-input");
const contentInput = document.getElementById("content-input");
const suggestionList = document.getElementById("ai-suggestions");
const preview = document.getElementById("preview");
const editorForm = document.getElementById("editor-form");
const editorMain = document.querySelector(".editor-main");
const aiStatus = document.getElementById("ai-status");
const restoreLocalButton = document.getElementById("restore-local");
const clearLocalButton = document.getElementById("clear-local");
const wordCount = document.getElementById("word-count");
const charCount = document.getElementById("char-count");
const readTime = document.getElementById("read-time");
const analysisNotes = document.getElementById("analysis-notes");
const structureRing = document.querySelector('[data-ring="structure"]');
const clarityRing = document.querySelector('[data-ring="clarity"]');
const concisenessRing = document.querySelector('[data-ring="conciseness"]');

let timerId = null;
let pendingController = null;
let localSaveTimerId = null;

const aiInterval = Number(editorMain?.dataset?.aiInterval || 2);
const aiDebounceMs = Math.max(aiInterval, 1) * 1000;

const localDraftKey = `author-portal-draft:${window.location.pathname}`;

function setStatus(text) {
  if (aiStatus) {
    aiStatus.textContent = text;
  }
}

function setSuggestions(items) {
  suggestionList.innerHTML = "";
  (items || ["No suggestions yet."]).forEach((text) => {
    const li = document.createElement("li");
    li.textContent = text;
    suggestionList.appendChild(li);
  });

  if (analysisNotes) {
    const bullets = (items || [])
      .filter((line) => typeof line === "string" && line.trim())
      .slice(0, 3)
      .map((line) => line.replace(/^\[[^\]]+\]\s*/, "").trim());

    analysisNotes.innerHTML = "";
    const source = bullets.length
      ? bullets
      : [
          "Vary sentence length to improve flow.",
          "Add one concrete example for stronger clarity.",
          "Tighten passive phrases in the middle section.",
        ];
    source.forEach((text) => {
      const li = document.createElement("li");
      li.textContent = text;
      analysisNotes.appendChild(li);
    });
  }
}

function refreshPreview() {
  const md = contentInput.value || "";
  preview.innerHTML = window.marked ? window.marked.parse(md) : md;
}

function updateWritingStats() {
  const text = contentInput.value || "";
  const words = text.trim() ? text.trim().split(/\s+/).length : 0;
  const chars = text.length;
  const minutes = Math.max(1, Math.ceil(words / 200));

  if (wordCount) {
    wordCount.textContent = `${words} words`;
  }
  if (charCount) {
    charCount.textContent = `${chars} chars`;
  }
  if (readTime) {
    readTime.textContent = `~${minutes} min read`;
  }
}

function saveLocalDraft() {
  const payload = {
    title: titleInput.value,
    content: contentInput.value,
    savedAt: new Date().toISOString(),
  };
  localStorage.setItem(localDraftKey, JSON.stringify(payload));
}

function queueLocalDraftSave() {
  if (localSaveTimerId) {
    clearTimeout(localSaveTimerId);
  }
  localSaveTimerId = setTimeout(saveLocalDraft, 500);
}

function restoreLocalDraft() {
  const savedRaw = localStorage.getItem(localDraftKey);
  if (!savedRaw) {
    return false;
  }
  try {
    const saved = JSON.parse(savedRaw);
    if (saved.title && !titleInput.value.trim()) {
      titleInput.value = saved.title;
    }
    if (saved.content && !contentInput.value.trim()) {
      contentInput.value = saved.content;
    }
    refreshPreview();
    updateWritingStats();
    setStatus("Local draft restored.");
    return true;
  } catch {
    return false;
  }
}

async function fetchSuggestions() {
  const content = contentInput.value.trim();
  const title = titleInput.value.trim();

  if (!content && !title) {
    setSuggestions(["Start writing to get suggestions."]);
    setStatus("Waiting for input...");
    return;
  }

  if (pendingController) {
    pendingController.abort();
  }
  pendingController = new AbortController();

  setSuggestions(["Analyzing your draft..."]);
  setStatus("Analyzing...");

  try {
    const response = await fetch("/api/ai/suggestions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title, content }),
      signal: pendingController.signal,
    });

    const data = await response.json();
    setSuggestions(data.suggestions || ["No suggestions returned."]);
    
    if (data.metrics) {
      const applyRing = (ringElement, score) => {
        if (!ringElement) return;
        ringElement.style.setProperty("--ring-percent", String(score));
        const label = ringElement.querySelector("span");
        if (label) {
          label.textContent = `${score}%`;
        }
      };
      applyRing(structureRing, data.metrics.structure || 0);
      applyRing(clarityRing, data.metrics.clarity || 0);
      applyRing(concisenessRing, data.metrics.conciseness || 0);
    }
    
    setStatus("Updated just now.");
  } catch (error) {
    if (error.name !== "AbortError") {
      setSuggestions(["Could not fetch AI suggestions right now."]);
      setStatus("AI unavailable right now.");
    }
  }
}

function queueSuggestionFetch() {
  if (timerId) {
    clearTimeout(timerId);
  }
  timerId = setTimeout(fetchSuggestions, aiDebounceMs);
}

if (titleInput && contentInput && suggestionList && preview && editorForm) {
  refreshPreview();
  setSuggestions(["Start writing to get suggestions."]);
  updateWritingStats();
  restoreLocalDraft();

  titleInput.addEventListener("input", () => {
    queueLocalDraftSave();
    queueSuggestionFetch();
  });
  contentInput.addEventListener("input", () => {
    refreshPreview();
    updateWritingStats();
    queueLocalDraftSave();
    queueSuggestionFetch();
  });

  if (clearLocalButton) {
    clearLocalButton.addEventListener("click", () => {
      localStorage.removeItem(localDraftKey);
      setStatus("Local draft cleared.");
    });
  }

  editorForm.addEventListener("submit", () => {
    localStorage.removeItem(localDraftKey);
  });

  document.addEventListener("keydown", (event) => {
    const isSaveCombo = (event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s";
    if (!isSaveCombo) {
      return;
    }
    event.preventDefault();
    const draftButton = editorForm.querySelector('button[name="action"][value="save_draft"]');
    if (draftButton) {
      draftButton.click();
    }
  });
}
