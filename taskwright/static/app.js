"use strict";

const library = document.querySelector("#library");
const editor = document.querySelector("#editor");
const message = document.querySelector("#message");
const dialog = document.querySelector("#create-dialog");
const createForm = document.querySelector("#create-form");
const state = {
  cases: [], entry: null, page: "Story", cut: 0, dirty: false, pending: false,
};

function el(tag, props = {}, ...children) {
  const element = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key.startsWith("on")) {
      element.addEventListener(key.slice(2), value);
    } else if (key in element) {
      element[key] = value;
    } else {
      element.setAttribute(key, value);
    }
  }
  element.append(...children.filter(child => child !== null && child !== undefined));
  return element;
}

function button(label, click, className = "", disabled = false) {
  return el("button", { type: "button", className, disabled, onclick: click }, label);
}

function box(title, content, action) {
  return el("section", { className: "card" },
    el("div", { className: "card-heading" }, el("h2", {}, title), action), content);
}

function grid(...children) {
  return el("div", { className: "form-grid" }, ...children);
}

function announce(text = "", error = false) {
  message.textContent = text;
  message.dataset.error = error;
  message.hidden = !text;
}

async function request(path, body) {
  const options = body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  };
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "The request failed.");
  return data;
}

async function run(work) {
  if (state.pending) return;
  state.pending = true;
  editor.inert = true;
  library.inert = true;
  createForm.inert = true;
  announce();
  try {
    await work();
  } catch (error) {
    if (dialog.open) {
      const note = createForm.querySelector("[role=alert]");
      note.textContent = error.message;
      note.hidden = false;
    } else {
      announce(error.message, true);
    }
  } finally {
    state.pending = false;
    editor.inert = false;
    library.inert = false;
    createForm.inert = false;
    editor.setAttribute("aria-busy", "false");
  }
}

function api(id) {
  return "/api/cases/" + encodeURIComponent(id);
}

async function fetchLibrary() {
  state.cases = (await request("/api/cases")).cases;
  renderLibrary();
}

function renderLibrary() {
  library.replaceChildren(...state.cases.map(item => {
    if (item.error) {
      return el("p", { className: "library-error", title: item.error }, item.id + " could not be loaded");
    }
    return el("button", {
      type: "button", className: "case-link subtle", onclick: () => openCase(item.id),
      "aria-current": item.id === state.entry?.case.id ? "page" : "false",
    }, el("span", {}, item.title || item.id, el("small", {}, item.domain)));
  }));
}

function leaveDraft() {
  return !state.dirty || window.confirm("Discard unsaved changes to this case?");
}

function openCase(id) {
  if (id === state.entry?.case.id || !leaveDraft()) return;
  run(async () => {
    state.entry = await request(api(id));
    state.dirty = false;
    state.page = "Story";
    state.cut = 0;
    render();
  });
}

function setDirty() {
  state.dirty = true;
  const save = editor.querySelector("#save");
  if (save) {
    save.disabled = false;
    save.textContent = "Save changes";
  }
  for (const control of editor.querySelectorAll("[data-requires-save]")) {
    control.disabled = true;
    control.hidden = control.tagName === "A";
  }
  const reviewState = editor.querySelector("#review-state");
  if (reviewState) {
    reviewState.textContent = "Unsaved changes";
    reviewState.dataset.state = "draft";
  }
  const qa = editor.querySelector("#qa-summary");
  if (qa) qa.replaceChildren(el("p", {}, "Save changes to run QA."));
}

function saveCase() {
  run(async () => {
    state.entry = await request(api(state.entry.case.id), {
      case: state.entry.case, etag: state.entry.etag,
    });
    state.dirty = false;
    render();
    announce("Case saved.");
    await fetchLibrary();
  });
}

function field(obj, key, label, options = {}) {
  const { area, type = "text", wide, choices, placeholder } = options;
  const input = choices ? el("select", {}, ...choices.map(choice => el("option", { value: choice }, choice)))
    : area ? el("textarea", { rows: area }) : el("input", { type });
  if (placeholder) input.placeholder = placeholder;
  input.value = obj[key];
  input.addEventListener("input", () => {
    obj[key] = input.value;
    setDirty();
  });
  return el("label", { className: wide ? "wide" : "" }, label, input);
}

function nextId(items, prefix) {
  const ids = new Set(items.map(item => item.id));
  let next = items.length + 1;
  while (ids.has(prefix + "-" + next)) next++;
  return prefix + "-" + next;
}

function storyPage(caseData) {
  return box("Expert story", grid(
    field(caseData, "title", "Case title"),
    field(caseData, "domain", "Domain"),
    field(caseData, "story", "People, timeline and decisions", {
      area: 12, wide: true,
      placeholder: "Describe who was involved, what happened in order, what each person knew, and where mistakes were likely.",
    }),
  ));
}

function recordsPage(caseData) {
  const records = caseData.records;
  const addRecord = button("Add record", () => {
    const id = nextId(records, "record");
    records.push({ id, date: "", filename: id + ".md", source: "synthetic", provenance: "", content: "" });
    setDirty();
    renderEditor();
  });
  const cards = records.map((record, index) =>
    box(record.filename || record.id || "New record", grid(
      field(record, "id", "Record ID"),
      field(record, "date", "Available on", { type: "date" }),
      field(record, "filename", "Workspace filename"),
      field(record, "source", "Source type", { choices: ["synthetic", "public", "sanitized", "restricted"] }),
      field(record, "provenance", "Provenance", { wide: true }),
      field(record, "content", "File contents", { wide: true, area: 7 }),
    ), button("Remove", () => {
      records.splice(index, 1);
      setDirty();
      renderEditor();
    }, "subtle danger")));
  return el("div", { className: "stack" },
    el("div", { className: "card-heading" }, el("h2", {}, "Case records"), addRecord),
    records.length ? null : el("p", { className: "empty" }, "Add the records the expert had at each point in the story."),
    ...cards);
}

function recordPicker(legend, records, selected) {
  return el("fieldset", { className: "wide" }, el("legend", {}, legend),
    ...records.map(record => el("label", { className: "check" }, el("input", {
      type: "checkbox", checked: selected.includes(record.id), onchange: event => {
        if (event.target.checked) {
          selected.push(record.id);
        } else {
          const index = selected.indexOf(record.id);
          if (index >= 0) selected.splice(index, 1);
        }
        setDirty();
      },
    }), record.filename + " · " + (record.date || "undated") + " · " + record.id)),
    records.length ? null : el("p", { className: "summary" }, "No records available."));
}

function rubricPage(caseData, cut) {
  const rubric = cut.rubric;
  const addCriterion = button("Add criterion", () => {
    rubric.push({ id: nextId(rubric, "check"), check: "", pass: "", fail: "", evidence: [] });
    setDirty();
    renderEditor();
  });
  return el("section", { className: "stack" },
    el("div", { className: "card-heading" }, el("h2", {}, "Hidden rubric"), addCriterion),
    ...rubric.map((criterion, index) =>
      box(criterion.check || criterion.id || "New criterion", grid(
        field(criterion, "id", "Criterion ID"),
        field(criterion, "check", "What to check"),
        field(criterion, "pass", "Pass condition", { area: 3 }),
        field(criterion, "fail", "Fail condition", { area: 3 }),
        recordPicker("Supporting records", caseData.records.filter(record => cut.records.includes(record.id)),
          criterion.evidence),
        citeRemovals(criterion.evidence, cut.records),
      ), button("Remove", () => {
        rubric.splice(index, 1);
        setDirty();
        renderEditor();
      }, "subtle danger"))));
}

function citeRemovals(ids, valid) {
  const missing = ids.filter(id => !valid.includes(id));
  if (!missing.length) return null;
  return el("div", { className: "actions wide" }, el("p", { className: "summary" }, "Missing references"),
    ...missing.map(id => button("Remove " + id, () => {
      ids.splice(ids.indexOf(id), 1);
      setDirty();
      renderEditor();
    }, "subtle danger")));
}

function reviewPanel(caseData, cut) {
  const report = state.entry.cuts[cut.id] || { state: "draft", issues: [] };
  const current = state.dirty ? "draft" : report.state;
  const labels = { draft: "Draft", stale: "Needs re-review", approved: "Approved", "changes-requested": "Changes requested" };
  const status = el("span", { className: "pill", id: "review-state", "data-state": current },
    state.dirty ? "Unsaved changes" : labels[current]);
  const qa = el("div", { className: "summary", id: "qa-summary" });
  if (state.dirty) {
    qa.append(el("p", {}, "Save changes to run QA."));
  } else if (report.issues.length) {
    qa.append(el("p", {}, "QA found issues."),
      el("ul", {}, ...report.issues.map(issue => el("li", {}, issue))));
  } else {
    qa.append(el("p", {}, "QA passed."));
  }
  if (cut.review) {
    qa.append(el("p", {}, "Last review by " + cut.review.reviewer + "."),
      cut.review.notes ? el("p", {}, cut.review.notes) : el("span"));
  }
  const reviewInput = { reviewer: cut.review?.reviewer || "", notes: cut.review?.notes || "" };
  function localField(key, label) {
    const input = el("input", { value: reviewInput[key], oninput: event => {
      reviewInput[key] = event.target.value;
    } });
    return el("label", {}, label, input);
  }
  function decide(decision) {
    run(async () => {
      state.entry = await request(api(caseData.id) + "/review", {
        cut: cut.id, decision, etag: state.entry.etag, ...reviewInput,
      });
      render();
      announce(decision === "approved" ? "Cut approved." : "Changes requested.");
    });
  }
  const approve = button("Approve", () => decide("approved"), "primary", state.dirty || !!report.issues.length);
  const returnForChanges = button("Request changes", () => decide("changes-requested"), "", state.dirty);
  approve.dataset.requiresSave = "";
  returnForChanges.dataset.requiresSave = "";
  const download = el("a", {
    className: "button", href: api(caseData.id) + "?export=" + encodeURIComponent(cut.id),
    hidden: state.dirty || current !== "approved", "data-requires-save": "",
  }, "Download workspace");
  return box("Expert review", el("div", { className: "stack" }, qa,
    grid(localField("reviewer", "Reviewer"), localField("notes", "Review notes")),
    el("div", { className: "actions" }, approve, returnForChanges, download)), status);
}

function cutsPage(caseData) {
  const cuts = caseData.cuts;
  const addCut = button("Add cut", () => {
    cuts.push({ id: nextId(cuts, "cut"), date: "", prompt: "", records: [], reference: "", rubric: [] });
    state.cut = cuts.length - 1;
    setDirty();
    renderEditor();
  });
  const cut = cuts[state.cut];
  const heading = el("div", { className: "card-heading" }, el("h2", {}, "Task candidates"), addCut);
  if (!cut) {
    return el("div", { className: "stack" }, heading, el("p", { className: "empty" },
      "Choose a point in the story where someone needed a deliverable. Add a cut to define what the agent would have seen."));
  }
  const select = el("select", { onchange: event => {
    state.cut = Number(event.target.value);
    renderEditor();
  } }, ...cuts.map((item, index) => el("option", { value: index, selected: index === state.cut }, item.id || "Unnamed cut")));
  const remove = button("Remove cut", () => {
    cuts.splice(state.cut, 1);
    state.cut = Math.max(0, state.cut - 1);
    setDirty();
    renderEditor();
  }, "subtle danger");
  return el("div", { className: "stack" }, heading, el("label", {}, "Active cut", select),
    box("Agent workspace", grid(
      field(cut, "id", "Cut ID"),
      field(cut, "date", "Cutoff date", { type: "date" }),
      field(cut, "prompt", "Task prompt", { wide: true, area: 5 }),
      recordPicker("Visible records", caseData.records, cut.records),
      citeRemovals(cut.records, caseData.records.map(record => record.id)),
    ), remove),
    box("Private reference", field(cut, "reference", "Example of a complete answer", { area: 6 })),
    rubricPage(caseData, cut),
    reviewPanel(caseData, cut));
}

function renderEditor() {
  const caseData = state.entry?.case;
  if (!caseData) {
    editor.replaceChildren(el("h1", {}, "Your cases"),
      el("p", { className: "empty" }, "Create a case to turn an expert workflow into a reviewed task."),
      button("Create a case", openDialog, "primary"));
    return;
  }
  const save = button(state.dirty ? "Save changes" : "Saved", saveCase, "primary", !state.dirty);
  save.id = "save";
  const tabs = { Story: storyPage, Records: recordsPage, Tasks: cutsPage };
  editor.replaceChildren(
    el("header", { className: "heading" }, el("div", {},
      el("p", { className: "muted" }, caseData.domain || "Case"),
      el("h1", {}, caseData.title || caseData.id)), save),
    el("nav", { className: "tabs", "aria-label": "Case sections" },
      ...Object.keys(tabs).map(name => el("button", {
        type: "button", className: "tab", "aria-pressed": String(state.page === name),
        onclick: () => { state.page = name; renderEditor(); },
      }, name))),
    tabs[state.page](caseData));
}

function render() {
  renderLibrary();
  renderEditor();
}

function openDialog() {
  if (state.pending || !leaveDraft()) return;
  createForm.reset();
  createForm.querySelector("[role=alert]").hidden = true;
  dialog.showModal();
}

createForm.prepend(el("p", { className: "danger", role: "alert", hidden: true }));
document.querySelector("#new-case").addEventListener("click", openDialog);
document.querySelector("#cancel-create").addEventListener("click", () => dialog.close());
createForm.addEventListener("submit", event => {
  event.preventDefault();
  const record = Object.fromEntries(new FormData(createForm));
  run(async () => {
    state.entry = await request("/api/cases", record);
    dialog.close();
    state.page = "Story";
    state.cut = 0;
    state.dirty = false;
    render();
    await fetchLibrary();
  });
});
window.addEventListener("beforeunload", event => {
  if (state.dirty) event.preventDefault();
});

run(async () => {
  await fetchLibrary();
  const first = state.cases.find(item => !item.error);
  if (first) state.entry = await request(api(first.id));
  render();
});
