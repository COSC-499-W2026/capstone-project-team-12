import { api } from "./api.js";
import { DIFFICULTIES, LANGUAGES, go, invitationsCard, leaderboardTable, me } from "./app.js";
import { busy, formatDate, h, mount, percent, showError, toast } from "./ui.js";

// ---- /teach/classes: the classes the account owns or assists, and (staff only) a form to create one

export async function renderClasses() {
  const [classes, p] = await Promise.all([api.get("/teacher/classes"), me()]);
  const staff = p.role === "staff";
  const name = h("input", { required: true, placeholder: "JAPN 101 - Fall 2026" });
  const semester = h("input", { required: true, placeholder: "2026W1", pattern: "\\d{4}(W|S)[12]" });
  const language = h("select", {}, Object.entries(LANGUAGES).map(([value, label]) => h("option", { value }, label)));
  const create = h("button", { class: "btn", type: "submit" }, "Create class");
  const created = h("div", {});
  mount(
    h("h1", {}, "My classes"),
    invitationsCard(() => renderClasses()),
    h("div", { class: "grid2" },
      h("div", {},
        classes.length
          ? classes.map((c) =>
              h("a", { class: "card", href: `#/teach/classes/${c.class_id}`, style: "display: block; text-decoration: none; color: inherit" },
                h("div", { class: "row", style: "justify-content: space-between" },
                  h("b", {}, c.name),
                  h("span", { class: c.archived_at ? "pill warn" : "pill" }, c.archived_at ? "Archived" : c.staff_role),
                ),
                h("p", { class: "muted" }, `${LANGUAGES[c.target_language]} · ${c.semester}`),
              ),
            )
          : h("p", { class: "card muted" }, "No classes yet"),
      ),
      staff && h("div", {},
        h("form", {
          class: "card stack",
          onsubmit: (event) => {
            event.preventDefault();
            busy(create, async () => {
              const result = await api.post("/teacher/classes", { name: name.value.trim(), semester: semester.value.trim(), language: language.value });
              created.replaceChildren(
                h("div", { class: "card stack" },
                  h("h2", {}, `${result.name} created`),
                  h("p", { class: "muted" }, "Students join with this code"),
                  h("div", { class: "code" }, formatCode(result.access_code)),
                  h("button", { class: "btn ghost", onclick: () => go(`/teach/classes/${result.class_id}`) }, "Open class"),
                ),
              );
            });
          },
        },
          h("h2", {}, "New class"),
          h("label", {}, "Name", name),
          h("label", {}, "Semester (UBC term code)", semester),
          h("label", {}, "Target language (fixed after creation)", language),
          create,
        ),
        created,
      ),
    ),
  );
}

// The newest active code large on screen; every code, the newest first, in a compact list below it
async function codeList(classId, archived, redraw) {
  const codes = await api.get(`/teacher/classes/${classId}/access-codes`);
  if (!codes.length) return [h("p", { class: "muted" }, "No access codes yet.")];
  const newestActive = codes.find((code) => code.is_active);
  const rows = codes.map((code) => {
    const deactivate = code.is_active && !archived ? h("button", { class: "btn ghost small" }, "Deactivate") : null;
    deactivate?.addEventListener("click", () => busy(deactivate, async () => {
      await api.patch(`/teacher/access-codes/${code.id}`);
      toast(`${formatCode(code.code)} no longer works for new students`);
      redraw();
    }));
    const uses = `${code.uses_count}${code.max_uses ? ` / ${code.max_uses}` : ""}`;
    return h("tr", {},
      h("td", { class: "mono" }, formatCode(code.code)),
      h("td", {}, uses),
      h("td", {}, code.is_active ? formatDay(code.expires_at) : h("span", { class: "pill bad" }, "Inactive")),
      h("td", {}, deactivate),
    );
  });
  return [
    newestActive ? h("div", { class: "code" }, formatCode(newestActive.code)) : h("p", { class: "muted" }, "No active code. Generate one for new students."),
    h("div", { class: "table-wrap code-list" },
      h("table", {},
        h("thead", {}, h("tr", {}, ["Code", "Used", "Expires", ""].map((c) => h("th", {}, c)))),
        h("tbody", {}, rows),
      ),
    ),
  ];
}

function formatDay(value) {
  return value ? new Date(value).toLocaleDateString() : "—";
}

// Codes are stored as 8 characters and shown as K7PM-3QXD
function formatCode(code) {
  const plain = code.replace("-", "");
  return plain.length === 8 ? `${plain.slice(0, 4)}-${plain.slice(4)}` : code;
}

// ---- /teach/classes/:id: access codes, settings, leaderboard, analytics and the export

export async function renderClass(id) {
  const classes = await api.get("/teacher/classes");
  const info = classes.find((c) => c.class_id === id);
  if (!info) {
    showError({ message: "Class not found" });
    return go("/teach/classes");
  }
  const owner = info.staff_role === "owner";
  const archived = Boolean(info.archived_at);

  const codeArea = h("div", { class: "stack" }, h("p", { class: "muted" }, "Loading…"));
  const drawCodes = () =>
    codeList(id, archived, drawCodes).then((items) => codeArea.replaceChildren(...items), (error) => codeArea.replaceChildren(errorLine(error)));
  const newCode = archived ? null : h("button", { class: "btn" }, "Generate access code");
  newCode?.addEventListener("click", () => busy(newCode, async () => {
    await api.post(`/teacher/classes/${id}/access-codes`, {});
    drawCodes();
  }));
  drawCodes();

  // Archiving ends every enrolment and open game in the class; only the owner may do it
  const archive = owner && !archived ? h("button", { class: "btn ghost" }, "Archive class") : null;
  archive?.addEventListener("click", () => {
    if (!confirm(`Archive ${info.name}? Students leave the class, open games end and the codes stop working. This can't be undone.`)) return;
    busy(archive, async () => {
      await api.post(`/teacher/classes/${id}/archive`, {});
      toast(`${info.name} archived`);
      renderClass(id);
    });
  });

  const toggle = h("input", { type: "checkbox", checked: info.leaderboard_enabled, disabled: !owner || archived });
  toggle.addEventListener("change", () => busy(null, async () => {
    await api.patch(`/teacher/classes/${id}`, { leaderboard_enabled: toggle.checked });
    toast(toggle.checked ? "Leaderboard on" : "Leaderboard off");
  }));

  const today = new Date();
  const weekAgo = new Date(today.getTime() - 7 * 24 * 60 * 60 * 1000);
  // en-CA formats a local date as YYYY-MM-DD
  const start = h("input", { type: "date", value: weekAgo.toLocaleDateString("en-CA") });
  const end = h("input", { type: "date", value: today.toLocaleDateString("en-CA") });
  const target = h("input", { type: "number", min: 1, value: 10, style: "width: 90px" });
  const reportArea = h("div", {});
  const showReport = h("button", { class: "btn" }, "Show participation");
  showReport.addEventListener("click", () => busy(showReport, async () => {
    const query = new URLSearchParams({ start_date: start.value, end_date: end.value, target_locations: target.value });
    const response = await api.download(`/teacher/classes/${id}/participation.csv?${query}`);
    const name = `${info.name} participation ${start.value} to ${end.value}.csv`;
    reportArea.replaceChildren(participationView(parseCsv(await response.text()), name));
  }));

  const analyticsArea = h("div", {}, h("p", { class: "muted" }, "Loading…"));
  const studentsArea = h("div", {}, h("p", { class: "muted" }, "Loading…"));
  const boardArea = h("div", {});
  const cluePlaysArea = h("div", {});
  const names = locationNames();

  const showCluePlays = h("button", { class: "btn ghost" }, "Show clue plays");
  showCluePlays.addEventListener("click", () => busy(showCluePlays, async () => {
    const query = new URLSearchParams({ start_date: start.value, end_date: end.value, page_size: 100 });
    const [page, rooms] = await Promise.all([api.get(`/teacher/classes/${id}/clue-plays?${query}`), names]);
    cluePlaysArea.replaceChildren(cluePlaysView(page, rooms));
  }));

  const drawStudents = () =>
    api.get(`/teacher/classes/${id}/students`).then(
      (s) => studentsArea.replaceChildren(studentsView(s, owner && !archived ? { classId: id, redraw: drawStudents } : null)),
      (error) => studentsArea.replaceChildren(errorLine(error)),
    );

  mount(
    h("p", {}, h("a", { href: "#/teach/classes" }, "← My classes")),
    h("h1", {}, info.name),
    h("div", { class: "row", style: "justify-content: space-between" },
      h("p", { class: "muted" }, `${LANGUAGES[info.target_language]} · ${info.semester} · ${info.staff_role}`),
      archived ? h("span", { class: "pill warn" }, `Archived ${formatDate(info.archived_at)}`) : archive,
    ),
    h("div", { class: "grid2" },
      h("div", { class: "card stack" }, h("h2", {}, "Access codes"), newCode, codeArea),
      h("div", { class: "card stack" },
        owner && !archived && taForm(id),
        h("h2", {}, "Settings"),
        h("label", { class: "row" }, toggle, "Class leaderboard"),
      ),
    ),
    h("div", { class: "card" }, h("h2", {}, "Class analytics"), analyticsArea),
    h("div", { class: "card" }, h("h2", {}, "Students"), studentsArea),
    h("div", { class: "card stack" },
      h("h2", {}, "Participation"),
      h("p", { class: "muted" }, "Locations each student completed in class games between these dates, against a target. Choose the columns, then download a file that opens in Excel."),
      h("div", { class: "row" }, h("label", {}, "From", start), h("label", {}, "To", end), h("label", {}, "Target locations", target)),
      showReport,
      reportArea,
    ),
    h("div", { class: "card stack" },
      h("h2", {}, "Clue plays"),
      h("p", { class: "muted" }, "How often each student played each clue, for the dates above"),
      showCluePlays,
      cluePlaysArea,
    ),
    h("div", {}, h("h2", {}, "Leaderboard"), boardArea),
  );

  Promise.all([api.get(`/teacher/classes/${id}/analytics`), names]).then(
    ([a, rooms]) => analyticsArea.replaceChildren(analyticsView(a, rooms)),
    (error) => analyticsArea.replaceChildren(errorLine(error)),
  );
  drawStudents();
  api.get(`/classes/${id}/leaderboard?page_size=50`).then((b) => boardArea.replaceChildren(leaderboardTable(b.items)), (error) => boardArea.replaceChildren(errorLine(error)));
}

// The owner invites a TA by email (the account must exist) or removes one, or a pending invitation
function taForm(classId) {
  const email = h("input", { type: "email", required: true, placeholder: "ta@demo.co" });
  const invite = h("button", { class: "btn", type: "submit" }, "Invite");
  const remove = h("button", { class: "btn ghost", type: "button" }, "Remove");
  const result = h("p", { class: "muted" });
  remove.addEventListener("click", () => {
    if (!email.reportValidity()) return;
    busy(remove, async () => {
      await api.del(`/teacher/classes/${classId}/staff`, { email: email.value.trim() });
      result.textContent = `${email.value.trim()} no longer assists this class`;
    });
  });
  return h("form", {
    class: "stack",
    onsubmit: (event) => {
      event.preventDefault();
      busy(invite, async () => {
        const sent = await api.post(`/teacher/classes/${classId}/staff`, { email: email.value.trim() });
        result.textContent = `Invitation ${sent.status} for ${sent.email}, open until ${formatDate(sent.expires_at)}`;
      });
    },
  },
    h("h2", {}, "Teaching assistants"),
    h("label", {}, "Email of a staff or student account", email),
    h("div", { class: "row" }, invite, remove),
    result,
  );
}

function errorLine(error) {
  return h("p", { class: "muted" }, error.message || "Couldn't load this");
}

function seconds(value) {
  if (value === null || value === undefined) return "—";
  return value < 60 ? `${Math.round(value)} s` : `${Math.round(value / 60)} min`;
}

// Analytics and clue plays name locations by id only. Staff may read the locations, so each row
// shows its room; a TA who is a student may not (room numbers are the answers), so the page numbers
// the locations instead, the same way in every table on the page.
async function locationNames() {
  let rooms = new Map();
  try {
    rooms = new Map((await api.get("/content/locations")).map((l) => [l.id, l.room_number || l.name]));
  } catch {
    // 403 for a student TA
  }
  const aliases = new Map();
  return {
    hidden: rooms.size === 0,
    get(id) {
      if (rooms.has(id)) return rooms.get(id);
      if (!aliases.has(id)) aliases.set(id, `Location ${aliases.size + 1}`);
      return aliases.get(id);
    },
  };
}

function plays(value) {
  return value === null || value === undefined ? "—" : value;
}

function analyticsView(a, names) {
  const t = a.class_stats;
  return h("div", { class: "stack" },
    h("div", { class: "grid2" },
      h("div", { class: "stat" }, h("span", { class: "muted" }, "Locations finished"), h("b", {}, t.finished)),
      h("div", { class: "stat" }, h("span", { class: "muted" }, "Success rate"), h("b", {}, t.finished ? percent(t.success_rate) : "—")),
      h("div", { class: "stat" }, h("span", { class: "muted" }, "Photo attempts"), h("b", {}, t.photo_attempts)),
      h("div", { class: "stat" }, h("span", { class: "muted" }, "Average time"), h("b", {}, seconds(t.average_time_seconds))),
      h("div", { class: "stat" }, h("span", { class: "muted" }, "Average clue plays"), h("b", {}, plays(t.average_clue_plays))),
    ),
    h("div", { class: "table-wrap" },
      h("table", {},
        h("thead", {}, h("tr", {}, ["Location", "Finished", "Completed", "Failed", "Success", "Photos", "Avg time", "Avg clue plays", "GPS overrides", "Flagged"].map((c) => h("th", {}, c)))),
        h("tbody", {},
          a.locations.map((l) =>
            h("tr", {}, [names.get(l.location_id), l.finished, l.completed, l.failed, l.finished ? percent(l.success_rate) : "—", l.photo_attempts, seconds(l.average_time_seconds), plays(l.average_clue_plays), l.gps_overrides, l.flagged_results].map((v) => h("td", {}, v))),
          ),
        ),
      ),
      !a.locations.length && h("p", { class: "muted" }, "No locations finished yet (completed or failed). Skipped locations don't count."),
      names.hidden && h("p", { class: "muted" }, "Room numbers are hidden from teaching assistants, since they are the answers, so locations are numbered."),
    ),
  );
}

const SUGGESTION = { suggest_easier: "Try an easier level", suggest_harder: "Try a harder level" };

// `manage` (owner of an active class only) adds Remove and Restore to each row
function studentsView(students, manage) {
  if (!students.length) return h("p", { class: "muted" }, "No students yet");
  const columns = ["Student", "Points", "Sessions", "Completed", "Failed", "Success", "Clue plays", "Streak", "Last played", "Difficulty hints", "Flags"];
  return h("div", { class: "table-wrap" },
    h("table", {},
      h("thead", {}, h("tr", {}, [...columns, ...(manage ? [""] : [])].map((c) => h("th", {}, c)))),
      h("tbody", {},
        students.map((s) =>
          h("tr", {},
            h("td", {}, s.username, s.is_active_enrollment ? "" : h("span", { class: "pill warn", style: "margin-left: 6px" }, "left")),
            h("td", {}, s.classroom_points),
            h("td", {}, s.sessions),
            h("td", {}, s.completed_locations),
            h("td", {}, s.failed_locations),
            h("td", {}, s.completed_locations + s.failed_locations ? percent(s.success_rate) : "—"),
            h("td", {}, s.total_clue_plays),
            h("td", {}, `${s.streak_days} d`),
            h("td", {}, formatDate(s.last_activity_at)),
            h("td", {}, s.difficulty_hints.filter((d) => d.suggestion).map((d) => h("div", {}, `${DIFFICULTIES[d.difficulty]}: ${SUGGESTION[d.suggestion] || d.suggestion}`))),
            h("td", {}, s.flags.map((f) => h("span", { class: "pill bad" }, f))),
            manage && h("td", {}, studentAction(s, manage)),
          ),
        ),
      ),
    ),
  );
}

// An active student can be removed; one who isn't can be restored if a teacher removed them
// (a student who left on their own gets 404, shown as the error)
function studentAction(student, { classId, redraw }) {
  const removing = student.is_active_enrollment;
  const button = h("button", { class: "btn ghost small" }, removing ? "Remove" : "Restore");
  button.addEventListener("click", () => {
    if (removing && !confirm(`Remove ${student.username} from the class? Their open game in it ends.`)) return;
    busy(button, async () => {
      const path = `/teacher/classes/${classId}/students/${student.student_id}`;
      await (removing ? api.del(path) : api.post(`${path}/restore`, {}));
      toast(removing ? `${student.username} removed` : `${student.username} restored`);
      redraw();
    });
  });
  return button;
}

function cluePlaysView(page, names) {
  if (!page.items.length) return h("p", { class: "muted" }, "No clue plays in these dates");
  return h("div", { class: "table-wrap" },
    h("table", {},
      h("thead", {}, h("tr", {}, ["Student", "Game started", "Location", "Plays", "Result"].map((c) => h("th", {}, c)))),
      h("tbody", {},
        page.items.map((p) =>
          h("tr", {}, [p.username, formatDate(p.game_started_at), names.get(p.location_id), p.clue_plays, p.result].map((v) => h("td", {}, v))),
        ),
      ),
    ),
    page.has_next_page && h("p", { class: "muted" }, `Showing the first ${page.items.length} of ${page.total}`),
  );
}

// The participation export (participation.csv) shown as a table with plain column names; the
// teacher picks the columns and downloads them as a CSV that Excel opens with the right characters
const PARTICIPATION_COLUMNS = {
  username: "Student",
  enrollment_status: "Status",
  distinct_completed_locations: "Locations completed",
  target_locations: "Target",
  participation_percent: "Participation (%)",
  sessions: "Games played",
  active_days: "Days played",
  points: "Points",
  badges: "Badges earned",
  is_active_enrollment: "In the class now",
  student_id: "Student ID",
};
const HIDDEN_BY_DEFAULT = new Set(["is_active_enrollment", "student_id"]);

function participationValue(key, value) {
  if (key === "is_active_enrollment") return value === "True" ? "Yes" : "No";
  if (key === "enrollment_status") return value.charAt(0).toUpperCase() + value.slice(1);
  return value;
}

function participationView(rows, fileName) {
  if (rows.length < 2) return h("p", { class: "muted" }, "No students in this class yet");
  const [header, ...data] = rows;
  const keys = Object.keys(PARTICIPATION_COLUMNS).filter((key) => header.includes(key));
  const records = data.filter((r) => r.length === header.length).map((r) => Object.fromEntries(header.map((key, i) => [key, participationValue(key, r[i])])));
  const chosen = new Set(keys.filter((key) => !HIDDEN_BY_DEFAULT.has(key)));
  const tableArea = h("div", {});
  const draw = () => {
    const shown = keys.filter((key) => chosen.has(key));
    tableArea.replaceChildren(h("div", { class: "table-wrap" },
      h("table", {},
        h("thead", {}, h("tr", {}, shown.map((key) => h("th", {}, PARTICIPATION_COLUMNS[key])))),
        h("tbody", {}, records.map((r) => h("tr", {}, shown.map((key) => h("td", {}, r[key]))))),
      ),
    ));
  };
  const boxes = keys.map((key) => {
    const box = h("input", { type: "checkbox", checked: chosen.has(key) });
    box.addEventListener("change", () => {
      if (box.checked) chosen.add(key);
      else chosen.delete(key);
      draw();
    });
    return h("label", { class: "row", style: "gap: 4px" }, box, PARTICIPATION_COLUMNS[key]);
  });
  const download = h("button", { class: "btn" }, "Download (Excel)");
  download.addEventListener("click", () => {
    const shown = keys.filter((key) => chosen.has(key));
    const lines = [shown.map((key) => PARTICIPATION_COLUMNS[key]), ...records.map((r) => shown.map((key) => r[key]))];
    // the byte order mark makes Excel read the file as UTF-8, so Japanese names show correctly
    saveFile(new Blob(["\u{feff}" + lines.map(csvLine).join("\r\n")], { type: "text/csv;charset=utf-8" }), fileName);
  });
  draw();
  return h("div", { class: "stack" },
    h("div", { class: "row", style: "flex-wrap: wrap; gap: 6px 14px" }, boxes),
    tableArea,
    download,
  );
}

// Quoted fields may hold commas, quotes and line breaks (RFC 4180)
function parseCsv(text) {
  const rows = [];
  let row = [];
  let field = "";
  let quoted = false;
  for (let i = 0; i < text.length; i += 1) {
    const c = text[i];
    if (quoted) {
      if (c === '"' && text[i + 1] === '"') {
        field += '"';
        i += 1;
      } else if (c === '"') quoted = false;
      else field += c;
    } else if (c === '"') quoted = true;
    else if (c === ",") {
      row.push(field);
      field = "";
    } else if (c === "\n") {
      row.push(field.replace(/\r$/, ""));
      rows.push(row);
      row = [];
      field = "";
    } else field += c;
  }
  if (field || row.length) rows.push([...row, field]);
  return rows;
}

function csvLine(values) {
  return values.map((v) => (/[",\r\n]/.test(String(v)) ? `"${String(v).replace(/"/g, '""')}"` : v)).join(",");
}

function saveFile(blob, name) {
  const link = h("a", { href: URL.createObjectURL(blob), download: name });
  document.body.append(link);
  link.click();
  link.remove();
}
