import { api } from "./api.js";
import { DIFFICULTIES, LANGUAGES, go } from "./app.js";
import { busy, formatDate, h, mount, showError, toast } from "./ui.js";

// Content manager pages (spec 5, A18-A20, A29): coverage, audio problem reports, locations and
// clues, bulk imports. Any staff account can read coverage and reports; changes need content
// rights, and the API answers 403 FORBIDDEN_ROLE without them.

const LEVELS = [1, 2, 3];
const REASONS = { cannot_hear: "Can't hear", wrong_content: "Wrong content", does_not_play: "Doesn't play", other: "Other" };

function subnav(active) {
  const link = (path, label) => h("a", { class: path === active ? "btn small" : "btn ghost small", href: `#${path}` }, label);
  return h("div", { class: "row", style: "margin-bottom: 14px" },
    link("/content", "Overview"),
    link("/content/locations", "Locations"),
    link("/content/import", "Import"),
  );
}

function loading() {
  return h("p", { class: "muted" }, "Loading…");
}

function failed(error) {
  return h("p", { class: "muted" }, error.message || "Couldn't load this");
}

function table(columns, rows) {
  return h("div", { class: "table-wrap" },
    h("table", {},
      h("thead", {}, h("tr", {}, columns.map((c) => h("th", {}, c)))),
      h("tbody", {}, rows),
    ),
  );
}

// ---- /content: what new games can draw, and the audio problem reports

export async function renderContent() {
  const language = h("select", { "aria-label": "Language" },
    Object.entries(LANGUAGES).map(([value, name]) => h("option", { value, selected: value === "ja" }, name)),
  );
  const status = h("select", { "aria-label": "Report status" },
    h("option", { value: "open" }, "Open"),
    h("option", { value: "resolved" }, "Resolved"),
  );
  const coverageArea = h("div", {}, loading());
  const reportsArea = h("div", {}, loading());
  const drawCoverage = () =>
    api.get("/content/coverage").then((c) => coverageArea.replaceChildren(coverageView(c, language.value)), (e) => coverageArea.replaceChildren(failed(e)));
  const drawReports = () => {
    const query = new URLSearchParams({ status: status.value, language: language.value, page_size: 50 });
    api.get(`/content/audio-reports?${query}`).then(
      (page) => reportsArea.replaceChildren(reportsView(page.items, status.value === "open", drawReports)),
      (e) => reportsArea.replaceChildren(failed(e)),
    );
  };
  language.addEventListener("change", () => {
    drawCoverage();
    drawReports();
  });
  status.addEventListener("change", drawReports);
  mount(
    subnav("/content"),
    h("div", { class: "row page-head" }, h("h1", {}, "Content"), language),
    h("div", { class: "card stack" }, h("h2", {}, "Coverage"), coverageArea),
    h("div", { class: "card stack" },
      h("div", { class: "row", style: "justify-content: space-between" }, h("h2", {}, "Audio problem reports"), status),
      reportsArea,
    ),
  );
  drawCoverage();
  drawReports();
}

function coverageView(report, language) {
  const lang = report.languages.find((l) => l.language === language);
  const missing = lang ? lang.missing_feedback_codes : [];
  const mark = (combo) => {
    if (!combo) return h("span", { class: "muted" }, "—");
    if (combo.playable) return h("span", { class: "pill ok" }, "Playable");
    const gaps = [!combo.has_primary_audio && "no audio", !combo.has_clue_text && "no text"].filter(Boolean);
    return h("span", { class: "pill warn" }, gaps.join(", ") || "not drawable");
  };
  const rows = report.locations.map((l) => {
    const combos = new Map(l.combinations.filter((c) => c.language === language).map((c) => [c.difficulty, c]));
    return h("tr", {},
      h("td", {}, h("a", { href: `#/content/locations/${l.id}` }, l.room_number || l.name)),
      h("td", {}, l.is_active ? "Active" : h("span", { class: "pill bad" }, "Deactivated")),
      LEVELS.map((d) => h("td", {}, mark(combos.get(d)))),
    );
  });
  return h("div", { class: "stack" },
    h("div", { class: "stats3" },
      LEVELS.map((d) => h("div", { class: "stat" },
        h("span", { class: "muted" }, `${DIFFICULTIES[d]} locations`),
        h("b", {}, lang?.difficulties.find((x) => x.difficulty === d)?.playable_locations ?? 0),
      )),
    ),
    h("p", { class: missing.length ? "" : "muted" },
      missing.length ? `Missing feedback phrases (no game can start until all 13 exist): ${missing.join(", ")}` : "All 13 feedback phrases are in place.",
    ),
    table(["Location", "Status", ...LEVELS.map((d) => DIFFICULTIES[d])], rows),
    h("p", { class: "muted" }, "Text is optional: the clue is audio only, so a recording is what makes a location playable."),
  );
}

function clipName(clip) {
  return clip.kind === "clue"
    ? `Clue · ${clip.room_number || "?"} · ${DIFFICULTIES[clip.difficulty]}`
    : `Feedback · ${clip.feedback_code}`;
}

function reportsView(items, open, redraw) {
  if (!items.length) return h("p", { class: "muted" }, open ? "No open reports." : "No resolved reports.");
  const rows = items.map((item) => {
    const resolve = open ? h("button", { class: "btn ghost small" }, "Resolve") : null;
    resolve?.addEventListener("click", () => busy(resolve, async () => {
      const result = await api.post("/content/audio-reports/resolve", item.clip);
      toast(`${result.resolved} report${result.resolved === 1 ? "" : "s"} resolved`);
      redraw();
    }));
    const reasons = Object.entries(item.reasons).map(([reason, count]) => `${REASONS[reason] || reason} ${count}`).join(", ");
    return h("tr", {},
      h("td", {}, clipName(item.clip)),
      h("td", {}, item.count),
      h("td", {}, reasons),
      h("td", {}, item.notes ?? (item.note_count ? `${item.note_count} (content managers only)` : "—")),
      h("td", {}, formatDate(item.last_reported_at)),
      open && h("td", {}, resolve),
    );
  });
  const columns = ["Clip", "Reports", "Reasons", "Notes", "Last reported"];
  return table(open ? [...columns, ""] : columns, rows);
}

// ---- /content/locations and /content/locations/:id: the list, a location's form and its clues

export async function renderContentLocations(id) {
  const [locations, coverage] = await Promise.all([api.get("/content/locations"), api.get("/content/coverage").catch(() => null)]);
  const location = id === "new" ? null : locations.find((l) => l.id === id);
  if (id && id !== "new" && !location) {
    showError({ message: "Location not found" });
    return go("/content/locations");
  }
  const editing = Boolean(id);
  const rows = [...locations]
    .sort((a, b) => (a.room_number || "").localeCompare(b.room_number || ""))
    .map((l) => h("tr", {},
      h("td", {}, h("a", { href: `#/content/locations/${l.id}` }, l.room_number || "—")),
      h("td", {}, l.name),
      h("td", {}, l.building_name),
      h("td", {}, l.floor_number ?? "—"),
      h("td", {}, l.gps_points.length),
      h("td", {}, `${l.gps_radius_meters} m`),
      h("td", {}, l.is_active ? "Active" : h("span", { class: "pill bad" }, "Deactivated")),
    ));
  mount(
    subnav("/content/locations"),
    h("div", { class: "row page-head" },
      h("h1", {}, "Locations"),
      h("a", { class: "btn small", href: "#/content/locations/new" }, "Add location"),
    ),
    editing && locationForm(location),
    location && cluesCard(location, coverage),
    h("div", { class: "card" }, table(["Room", "Name", "Building", "Floor", "Entrances", "Radius", "Status"], rows)),
  );
}

function locationForm(location) {
  const l = location || { name: "", building_name: "", floor_number: null, room_number: "", accepted_answers: [], gps_points: [], gps_radius_meters: 30, is_active: true };
  const name = h("input", { required: true, value: l.name });
  const building = h("input", { required: true, value: l.building_name });
  const floor = h("input", { type: "number", value: l.floor_number ?? "" });
  const room = h("input", { required: true, placeholder: "SCI 125", value: l.room_number || "" });
  const answers = h("input", { placeholder: "Leave empty to accept the room number", value: l.accepted_answers.join(", ") });
  const entrances = h("textarea", { rows: 3, required: true, placeholder: "49.9402489,-119.3962751" });
  entrances.value = l.gps_points.map((p) => `${p.lat},${p.lng}`).join("\n");
  const radius = h("input", { type: "number", min: 1, required: true, value: l.gps_radius_meters });
  const active = h("input", { type: "checkbox", checked: l.is_active });
  const save = h("button", { class: "btn", type: "submit" }, location ? "Save" : "Add location");
  const deactivate = location?.is_active ? h("button", { class: "btn ghost", type: "button" }, "Deactivate") : null;
  deactivate?.addEventListener("click", () => {
    if (!confirm(`Deactivate ${location.room_number}? New games stop drawing it; games that hold it skip it.`)) return;
    busy(deactivate, async () => {
      await api.del(`/content/locations/${location.id}`);
      toast(`${location.room_number} deactivated`);
      renderContentLocations(location.id);
    });
  });
  return h("form", {
    class: "card stack",
    onsubmit: (event) => {
      event.preventDefault();
      busy(save, async () => {
        const body = {
          name: name.value.trim(),
          building_name: building.value.trim(),
          floor_number: floor.value === "" ? null : Number(floor.value),
          room_number: room.value.trim(),
          accepted_answers: answers.value.split(",").map((a) => a.trim()).filter(Boolean),
          gps_points: entrances.value.split(/[\n;]/).map((line) => line.trim()).filter(Boolean).map((line) => {
            const [lat, lng] = line.split(",").map(Number);
            return { lat, lng };
          }),
          gps_radius_meters: Number(radius.value),
          is_active: active.checked,
        };
        const saved = location ? await api.put(`/content/locations/${location.id}`, body) : await api.post("/content/locations", body);
        toast(`${saved.room_number} saved`);
        go(`/content/locations/${saved.id}`);
        if (location) renderContentLocations(saved.id);
      });
    },
  },
    h("h2", {}, location ? `Edit ${location.room_number}` : "New location"),
    h("div", { class: "grid2" },
      h("label", {}, "Name", name),
      h("label", {}, "Building", building),
      h("label", {}, "Room number", room),
      h("label", {}, "Floor", floor),
    ),
    h("label", {}, "Accepted answers (comma-separated)", answers),
    h("label", {}, "Entrances, one \"lat,lng\" per line", entrances),
    h("div", { class: "row" }, h("label", {}, "Arrival radius (m)", radius), h("label", { class: "row" }, active, "Active")),
    h("div", { class: "row" }, save, deactivate, h("a", { class: "btn ghost", href: "#/content/locations" }, "Close")),
  );
}

// One row per difficulty in the chosen language: the clue text and a new recording
function cluesCard(location, coverage) {
  const language = h("select", { "aria-label": "Language" },
    Object.entries(LANGUAGES).map(([value, name]) => h("option", { value, selected: value === "ja" }, name)),
  );
  const rowsArea = h("div", { class: "stack" });
  const combos = coverage?.locations.find((l) => l.id === location.id)?.combinations || [];
  const draw = () => rowsArea.replaceChildren(...LEVELS.map((d) => clueRow(location, d, language.value, combos.find((c) => c.difficulty === d && c.language === language.value))));
  language.addEventListener("change", draw);
  draw();
  return h("div", { class: "card stack" },
    h("div", { class: "row", style: "justify-content: space-between" }, h("h2", {}, "Clues"), language),
    h("p", { class: "muted" }, "A recording is checked like any upload (MP3 or M4A, length and size limits) and becomes the clue's primary one."),
    rowsArea,
  );
}

function clueRow(location, difficulty, language, combo) {
  const path = `/content/locations/${location.id}/clues/${difficulty}/${language}`;
  const text = h("input", { placeholder: "Optional text for staff; students only hear the clue" });
  const saveText = h("button", { class: "btn ghost small", type: "button" }, "Save text");
  saveText.addEventListener("click", () => busy(saveText, async () => {
    await api.put(path, { text: text.value.trim() || null });
    toast(`${DIFFICULTIES[difficulty]} clue text saved`);
  }));
  const file = h("input", { type: "file", accept: ".mp3,.m4a,audio/mpeg,audio/mp4" });
  const upload = h("button", { class: "btn small", type: "button" }, "Upload recording");
  upload.addEventListener("click", () => {
    if (!file.files[0]) return toast("Choose an MP3 or M4A file first");
    busy(upload, async () => {
      const form = new FormData();
      form.append("file", file.files[0]);
      form.append("make_primary", "true");
      const saved = await api.upload(`${path}/audio`, form);
      toast(`Recording saved (${saved.duration_seconds.toFixed(1)} s)`);
      renderContentLocations(location.id);
    });
  });
  const state = combo?.playable ? h("span", { class: "pill ok" }, "Playable") : h("span", { class: "pill warn" }, combo?.has_primary_audio ? "Not drawable" : "No recording");
  return h("div", { class: "stack", style: "border-top: 1px solid rgba(0,0,0,.08); padding-top: 10px" },
    h("div", { class: "row", style: "justify-content: space-between" }, h("b", {}, DIFFICULTIES[difficulty]), state),
    h("div", { class: "row" }, text, saveText),
    h("div", { class: "row" }, file, upload),
  );
}

// ---- /content/import: locations CSV (with a dry run), clue and feedback recordings as zips

export function renderContentImport() {
  mount(
    subnav("/content/import"),
    h("h1", {}, "Import"),
    importCard({
      title: "Locations (CSV)",
      hint: "Columns: name, building_name, room_number, entrances (\"lat,lng;lat,lng\"), and optionally floor_number and gps_radius_meters. A room number already in use is rejected; extra accepted answers are added by editing the location.",
      accept: ".csv,text/csv",
      path: "/content/import/locations",
      dryRun: true,
    }),
    importCard({
      title: "Clue recordings (zip)",
      hint: "Files named ROOM_difficulty_language.m4a (or .mp3), e.g. SCI125_1_ja.m4a. Each becomes its clue's primary recording.",
      accept: ".zip,application/zip",
      path: "/content/import/clue-audio",
    }),
    importCard({
      title: "Feedback phrases (zip)",
      hint: "Files named CODE_language.m4a (or .mp3), e.g. NAV_START_ja.m4a. Each replaces that phrase.",
      accept: ".zip,application/zip",
      path: "/content/import/feedback-audio",
    }),
  );
}

function importCard({ title, hint, accept, path, dryRun }) {
  const file = h("input", { type: "file", accept, required: true });
  const check = dryRun ? h("input", { type: "checkbox", checked: true }) : null;
  const submit = h("button", { class: "btn", type: "submit" }, "Import");
  const result = h("div", {});
  return h("form", {
    class: "card stack",
    onsubmit: (event) => {
      event.preventDefault();
      busy(submit, async () => {
        const form = new FormData();
        form.append("file", file.files[0]);
        const query = check ? `?dry_run=${check.checked}` : "";
        result.replaceChildren(importReport(await api.upload(path + query, form)));
      });
    },
  },
    h("h2", {}, title),
    h("p", { class: "muted" }, hint),
    file,
    check && h("label", { class: "row" }, check, "Check only (dry run): nothing is saved"),
    submit,
    result,
  );
}

function importReport(report) {
  const imported = report.imported || [];
  const rejected = report.rejected || [];
  const what = (item) => item.file || `Row ${item.row}${item.room_number ? ` (${item.room_number})` : ""}`;
  return h("div", { class: "stack" },
    h("p", {}, h("b", {}, report.dry_run ? `${imported.length} would be imported` : `${imported.length} imported`), `, ${rejected.length} rejected`),
    imported.length > 0 && h("p", { class: "muted" }, imported.map(what).join(", ")),
    rejected.length > 0 && table(["File or row", "Code", "Reason"], rejected.map((r) => h("tr", {}, h("td", {}, what(r)), h("td", {}, r.code), h("td", {}, r.reason)))),
  );
}
