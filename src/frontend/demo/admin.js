import { api } from "./api.js";
import { DIFFICULTIES, LANGUAGES } from "./app.js";
import { capital, day, dayTime, reportView, saveFile, yesNoText } from "./report.js";
import { busy, h, mount, toast } from "./ui.js";

// Admin pages (spec 6, A23-A27), one per part of the admin API. Accounts (GET /admin/users):
// support for any account: email, password reset, details (export), deletion. Staff
// (/admin/staff): teacher accounts: create, content rights, deactivate, classes and transfer.
// Every change is recorded in the admin audit log.

function subnav(active) {
  const link = (path, label) => h("a", { class: path === active ? "btn small" : "btn ghost small", href: `#${path}` }, label);
  return h("div", { class: "row", style: "margin-bottom: 14px" }, link("/admin/users", "Accounts"), link("/admin/staff", "Staff"));
}

function table(columns, rows) {
  return h("div", { class: "table-wrap" },
    h("table", {},
      h("thead", {}, h("tr", {}, columns.map((c) => h("th", {}, c)))),
      h("tbody", {}, rows),
    ),
  );
}

function small(label, action) {
  const button = h("button", { class: "btn ghost small", type: "button" }, label);
  button.addEventListener("click", () => action(button));
  return button;
}

// ---- /admin/users: find accounts by text, role, status, class or teacher; fix an email, send a
// reset link, see an account's details, delete it; download the list for Excel

const ROLES = { student: "Student", staff: "Teacher", admin: "Admin" };

export async function renderAdminUsers() {
  const q = h("input", { type: "search", placeholder: "Search email or username", "aria-label": "Search" });
  const type = select("Type", { "": "Everyone", staff: "Teachers", ta: "Teaching assistants", student: "Students", admin: "Admins" });
  const status = select("Status", { "": "Active and deactivated", active: "Active", deactivated: "Deactivated" });
  const teacherFilter = select("Teacher", { "": "All teachers" });
  const classFilter = select("Class", { "": "All classes" });
  const classesArea = h("div", {});
  const list = h("div", {}, h("p", { class: "muted" }, "Loading accounts and their classes…"));
  const detail = h("div", {});
  let data = null;

  const show = () => {
    if (!data) return;
    const text = q.value.trim().toLowerCase();
    const teacher = teacherFilter.value;
    const classId = classFilter.value;
    const teacherClasses = teacher ? data.classesOfTeacher(teacher) : null;
    // the class menu offers the chosen teacher's classes only
    const offered = teacherClasses || [...data.classes.values()];
    if (classId && !offered.some((c) => c.id === classId)) classFilter.value = "";
    classFilter.replaceChildren(h("option", { value: "" }, teacher ? "All their classes" : "All classes"),
      ...offered.map((c) => h("option", { value: c.id, selected: c.id === classFilter.value }, `${c.name} (${c.semester})`)));
    const inClass = classFilter.value ? data.classes.get(classFilter.value) : null;
    const rows = data.accounts.filter((u) =>
      (!text || u.username.toLowerCase().includes(text) || u.email.toLowerCase().includes(text)) &&
      (!type.value || data.typeOf(u) === type.value) &&
      (!status.value || (status.value === "active") === u.is_active) &&
      (!inClass || inClass.members.has(u.id)) &&
      (!teacherClasses || inClass || u.id === teacher || teacherClasses.some((c) => c.members.has(u.id))),
    );
    classesArea.replaceChildren(classesOverview(offered, teacher ? data.byId.get(teacher).username : null, (id) => {
      classFilter.value = id;
      show();
    }));
    list.replaceChildren(usersReport(rows, data, inClass, redraw, detail));
  };
  // a full reload reads the exports again (after a transfer or a deletion); other changes keep them
  const redraw = async (full = false) => {
    data = await loadAccounts(full ? null : data);
    teacherFilter.replaceChildren(h("option", { value: "" }, "All teachers"),
      ...data.accounts.filter((u) => u.role === "staff").map((t) => h("option", { value: t.id, selected: t.id === teacherFilter.value }, t.username)));
    show();
  };
  q.addEventListener("input", show);
  [type, status, teacherFilter, classFilter].forEach((s) => s.addEventListener("change", show));

  mount(
    subnav("/admin/users"),
    h("div", { class: "row page-head" }, h("h1", {}, "Accounts"), h("div", { class: "head-search" }, q)),
    h("p", { class: "muted" }, "Every student, teacher and admin account: change an email, send a password reset, view an account's details or delete it. Teacher rights, deactivation and class transfer are on Staff."),
    h("div", { class: "card stack" },
      h("div", { class: "row" }, type, status, teacherFilter, classFilter),
      h("p", { class: "muted small-print" }, "Classes come from each account's data export, so opening this page records an export per account in the audit log."),
    ),
    classesArea,
    detail,
    h("div", { class: "card" }, list),
  );
  try {
    await redraw();
  } catch (error) {
    list.replaceChildren(h("p", { class: "muted" }, error.message));
  }
}

// Every account, and the classes built from their exports: who owns, assists and is enrolled in
// each one (the admin API has no class list)
async function loadAccounts(previous) {
  const accounts = await allPages(`/admin/users?${new URLSearchParams({ q: "@" })}`);
  const byId = new Map(accounts.map((u) => [u.id, u]));
  const held = new Map(await Promise.all(accounts.filter((u) => u.role !== "admin").map(async (u) => {
    if (previous?.held.has(u.id)) return [u.id, previous.held.get(u.id)];
    const exported = await (await api.download(`/admin/users/${u.id}/export`)).json();
    return [u.id, accountClasses(exported)];
  })));
  const classes = new Map();
  for (const [userId, list] of held) {
    for (const c of list) {
      if (!classes.has(c.id)) classes.set(c.id, { id: c.id, name: c.name, semester: c.semester, owners: [], tas: [], students: [], members: new Map() });
      const entry = classes.get(c.id);
      const member = { user: byId.get(userId), as: c.as, active: c.active };
      entry.members.set(userId, member);
      if (c.as === "Owner") entry.owners.push(member);
      else if (c.as === "Teaching assistant") entry.tas.push(member);
      else entry.students.push(member);
    }
  }
  return {
    accounts,
    byId,
    classes,
    held,
    // a student who assists any class counts as a teaching assistant
    typeOf: (u) => (u.role === "student" && (held.get(u.id) || []).some((c) => c.as === "Teaching assistant") ? "ta" : u.role),
    classesOfTeacher: (id) => [...classes.values()].filter((c) => c.members.get(id)?.as === "Owner" || c.members.get(id)?.as === "Teaching assistant"),
  };
}

function select(label, options) {
  return h("select", { "aria-label": label }, Object.entries(options).map(([value, text]) => h("option", { value }, text)));
}

// Every page of a list (100 at a time)
async function allPages(path) {
  const items = [];
  for (let page = 1; ; page += 1) {
    const result = await api.get(`${path}${path.includes("?") ? "&" : "?"}page=${page}&page_size=100`);
    items.push(...result.items);
    if (!result.has_next_page) return items;
  }
}

function accountClasses(data) {
  return [
    ...data.class_enrolments.map((c) => ({ id: c.class_id, name: c.class_name, semester: c.semester, as: "Student", from: c.joined_at, to: c.left_at, language: c.language, active: c.is_active })),
    ...data.ta_roles.map((c) => ({ id: c.class_id, name: c.class_name, semester: c.semester, as: "Teaching assistant", from: c.added_at, active: true })),
    ...data.owned_classes.map((c) => ({ id: c.class_id, name: c.class_name, semester: c.semester, as: "Owner", from: c.added_at, active: true })),
  ];
}

// The classes shown (all, or the chosen teacher's) with their owner and how many TAs and
// students they have; a class name picks that class as the filter
function classesOverview(classes, teacherName, pick) {
  const rows = classes.map((c) => {
    const name = h("button", { class: "link-button", type: "button" }, c.name);
    name.addEventListener("click", () => pick(c.id));
    return h("tr", {},
      h("td", {}, name),
      h("td", {}, c.semester),
      h("td", {}, c.owners.map((m) => m.user?.username).join(", ") || "—"),
      h("td", {}, c.tas.map((m) => m.user?.username).join(", ") || "—"),
      h("td", {}, String(c.students.filter((m) => m.active).length)),
    );
  });
  return h("div", { class: "card stack" },
    h("h2", {}, teacherName ? `Classes of ${teacherName}` : "Classes"),
    rows.length
      ? h("div", { class: "table-wrap" }, h("table", {},
          h("thead", {}, h("tr", {}, ["Class", "Semester", "Owner", "Teaching assistants", "Students"].map((c) => h("th", {}, c)))),
          h("tbody", {}, rows),
        ))
      : h("p", { class: "muted" }, "No classes."),
    rows.length && h("p", { class: "muted" }, "Pick a class name to list its members, then tick some or all of them to download."),
  );
}

const TYPES = { admin: "Admin", staff: "Teacher", ta: "Teaching assistant", student: "Student" };
// teachers first, then TAs, then students, in a sort by type or class role
const RANK = { Admin: 0, Owner: 1, Teacher: 1, "Teaching assistant": 2, Student: 3 };

function usersReport(rows, data, inClass, redraw, detail) {
  const kind = (u) => TYPES[data.typeOf(u)];
  const classRole = (u) => {
    const member = inClass?.members.get(u.id);
    if (!member) return "";
    return member.active ? member.as : `${member.as} (left)`;
  };
  const columns = [
    { key: "username", label: "Username" },
    { key: "email", label: "Email" },
    inClass
      ? { key: "class_role", label: `Role in ${inClass.name}`, value: classRole, sort: (u) => RANK[inClass.members.get(u.id)?.as] ?? 9 }
      : { key: "type", label: "Type", value: kind, sort: (u) => RANK[kind(u)] ?? 9 },
    { key: "is_active", label: "Status", value: (u) => (u.is_active ? "Active" : "Deactivated") },
    { key: "email_verified_at", label: "Email verified", value: (u) => yesNoText(u.email_verified_at) },
    { key: "classes", label: "Classes", value: (u) => (data.held.get(u.id) || []).map((c) => `${c.name} (${c.as})`).join("; "), hidden: Boolean(inClass) },
    { key: "created_at", label: "Account created", value: (u) => day(u.created_at), hidden: true },
  ];
  const stamp = new Date().toLocaleDateString("en-CA");
  return reportView({
    rows,
    columns,
    fileName: inClass ? `${inClass.name} members ${stamp}.csv` : `accounts ${stamp}.csv`,
    empty: "No accounts match.",
    sortBy: columns[2].key,
    toolbar: (selected) => supportActions(selected, redraw, detail),
    rowLabel: (u) => u.username,
  });
}

// Buttons for the chosen rows that only appear when they apply: one(...) when exactly one row is
// chosen, many(...) for every chosen account it fits, with the count when several are chosen
function actionKit(selected, redraw) {
  const single = selected.length === 1 ? selected[0] : null;
  return {
    one(label, applies, action, { danger = false } = {}) {
      if (!single || !applies(single)) return null;
      const button = h("button", { class: `btn small${danger ? " danger" : ""}`, type: "button" }, label);
      button.addEventListener("click", () => action(single, button));
      return button;
    },
    many(label, applies, action, done, { ask, danger = false } = {}) {
      const targets = selected.filter(applies);
      if (!targets.length) return null;
      const button = h("button", { class: `btn ghost small${danger ? " danger" : ""}`, type: "button" }, label + (selected.length > 1 ? ` (${targets.length})` : ""));
      button.addEventListener("click", () => {
        if (ask && !confirm(ask(targets))) return;
        busy(button, () => forEach(targets, action, done, redraw));
      });
      return button;
    },
  };
}

const notAdmin = (u) => u.role !== "admin";
const isTeacher = (u) => u.role === "staff";

// Accounts page: support for any student or teacher (PATCH email, reset-link, export, DELETE)
function supportActions(selected, redraw, detail) {
  const { one, many } = actionKit(selected, redraw);
  return [
    one("View details", notAdmin, (u, b) => busy(b, async () => {
      detail.replaceChildren(await detailsCard(u));
      detail.scrollIntoView({ behavior: "smooth" });
    })),
    one("Change email", notAdmin, (u, b) => editEmail(u, b, redraw)),
    many("Send password reset", (u) => notAdmin(u) && u.is_active, (u) => api.post(`/admin/users/${u.id}/reset-link`, {}), "sent a reset email (Mailpit, localhost:8025)"),
    one("Delete account", notAdmin, (u, b) => deleteUser(u, b, () => redraw(true)), { danger: true }),
  ];
}

// Staff page: what only teacher accounts have (content rights, deactivate, classes and transfer)
function staffActions(selected, redraw, detail) {
  const { one, many } = actionKit(selected, redraw);
  return [
    one("Classes and transfer", isTeacher, (u, b) => busy(b, async () => {
      detail.replaceChildren(await classesCard(u, () => redraw(true)));
      detail.scrollIntoView({ behavior: "smooth" });
    })),
    many("Give content rights", (u) => isTeacher(u) && !u.can_manage_content, (u) => api.patch(`/admin/users/${u.id}`, { can_manage_content: true }), "given content rights"),
    many("Remove content rights", (u) => isTeacher(u) && u.can_manage_content, (u) => api.patch(`/admin/users/${u.id}`, { can_manage_content: false }), "lost content rights"),
    many("Reactivate", (u) => isTeacher(u) && !u.is_active, (u) => api.post(`/admin/users/${u.id}/reactivate`, {}), "reactivated"),
    many("Deactivate", (u) => isTeacher(u) && u.is_active, (u) => api.post(`/admin/users/${u.id}/deactivate`, {}), "deactivated", {
      danger: true,
      ask: (list) => `Deactivate ${list.map((u) => u.username).join(", ")}? They are signed out everywhere and can't sign in. Their classes are kept.`,
    }),
  ];
}

// One request per account, one after the other; refused ones are named and the rest still run
async function forEach(accounts, action, done, redraw) {
  const refused = [];
  for (const account of accounts) {
    try {
      await action(account);
    } catch (error) {
      refused.push(`${account.username}: ${error.message}`);
    }
  }
  const ok = accounts.length - refused.length;
  toast(`${ok} account${ok === 1 ? "" : "s"} ${done}${refused.length ? `. Refused: ${refused.join("; ")}` : ""}`);
  await redraw();
}

// An account's data export shown as readable tables, each one downloadable; the full JSON stays
// available for a privacy request (A21), from the same export
async function detailsCard(user) {
  const data = await (await api.download(`/admin/users/${user.id}/export`)).json();
  const p = data.profile;
  const classes = accountClasses(data);
  const className = new Map(classes.map((c) => [c.id, c.name]));
  const file = (part) => `${user.username} ${part}.csv`;
  const fact = (label, value) => [h("span", { class: "muted" }, label), h("b", {}, value || "—")];
  const fullCopy = h("button", { class: "btn ghost small", type: "button" }, "Full copy for a privacy request (JSON)");
  fullCopy.addEventListener("click", () => saveFile(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }), `${user.username} data export.json`));
  const section = (title, view) => h("div", { class: "stack" }, h("h3", {}, title), view);
  return h("div", { class: "card stack" },
    h("div", { class: "row", style: "justify-content: space-between" },
      h("h2", {}, user.username),
      h("button", { class: "btn ghost small", type: "button", onclick: (e) => e.currentTarget.closest(".card").remove() }, "Close"),
    ),
    h("div", { class: "facts" },
      fact("Email", p.email),
      fact("Role", ROLES[p.role]),
      fact("Status", p.is_active ? "Active" : "Deactivated"),
      fact("Email verified", day(p.email_verified_at)),
      fact("Account created", day(p.created_at)),
      p.role === "student" && fact("Current class", className.get(p.current_class_id) || "Practice"),
      p.role === "student" && fact("Practice language", LANGUAGES[p.preferred_language]),
      data.streak && fact("Streak", `${data.streak.current_streak_days} days (best ${data.streak.best_streak_days})`),
    ),
    section("Classes", reportView({
      rows: classes,
      fileName: file("classes"),
      empty: "No classes.",
      columns: [
        { key: "name", label: "Class" },
        { key: "semester", label: "Semester" },
        { key: "as", label: "Role in class" },
        { key: "from", label: "Since", value: (c) => day(c.from) },
        { key: "to", label: "Left", value: (c) => day(c.to), hidden: true },
        { key: "active", label: "Still in it", value: (c) => yesNoText(c.active) },
      ],
    })),
    p.role === "student" && section("Games", reportView({
      rows: data.sessions,
      fileName: file("games"),
      empty: "No games yet.",
      columns: [
        { key: "started_at", label: "Started", value: (s) => dayTime(s.started_at) },
        { key: "class_id", label: "Class", value: (s) => (s.class_id ? className.get(s.class_id) : "Practice") },
        { key: "target_language", label: "Language", value: (s) => LANGUAGES[s.target_language] },
        { key: "difficulty", label: "Level", value: (s) => DIFFICULTIES[s.difficulty] },
        { key: "completed", label: "Locations completed", value: (s) => s.locations.filter((l) => l.status === "completed").length },
        { key: "total_score", label: "Score" },
        { key: "state", label: "State", value: (s) => capital(s.state) },
        { key: "end_reason", label: "Ended by", value: (s) => capital(s.end_reason), hidden: true },
        { key: "shuffles_used", label: "Shuffles", hidden: true },
      ],
    })),
    p.role === "student" && section("Points and badges", h("div", { class: "grid2" },
      reportView({
        rows: data.points.totals,
        fileName: file("points"),
        empty: "No points yet.",
        columns: [
          { key: "language", label: "Language", value: (t) => LANGUAGES[t.language] },
          { key: "total_points", label: "Points" },
        ],
      }),
      reportView({
        rows: data.badges,
        fileName: file("badges"),
        empty: "No badges yet.",
        columns: [
          { key: "achievement_key", label: "Badge", value: (b) => capital(b.achievement_key) },
          { key: "language", label: "Language", value: (b) => LANGUAGES[b.language] },
          { key: "unlocked_at", label: "Earned", value: (b) => day(b.unlocked_at) },
        ],
      }),
    )),
    p.role === "student" && h("p", { class: "muted" }, `${data.photos.length} sign photo${data.photos.length === 1 ? "" : "s"} kept (deleted after 90 days).`),
    h("div", { class: "row" }, fullCopy, h("span", { class: "muted" }, "Opening these details is recorded in the audit log as an export.")),
  );
}

// A corrected address counts as verified, so a reset link can go to it next
function editEmail(user, button, redraw) {
  const email = prompt(`New email for ${user.username}`, user.email);
  if (!email || email.trim() === user.email) return;
  busy(button, async () => {
    await api.patch(`/admin/users/${user.id}`, { email: email.trim() });
    toast(`${user.username}'s email is now ${email.trim()}`);
    redraw();
  });
}

// Deleting anonymises the account; the API asks for the username, typed exactly
function deleteUser(user, button, redraw) {
  const typed = prompt(`Delete ${user.username}? This anonymises the account and can't be undone. Type the username to confirm.`);
  if (typed === null) return;
  busy(button, async () => {
    await api.del(`/admin/users/${user.id}`, { username: typed });
    toast(`${user.username} deleted`);
    redraw();
  });
}

// The classes a teacher owns (from the export, which lists them) with a transfer to another teacher
async function classesCard(user, redraw) {
  const [data, staff] = await Promise.all([
    (await api.download(`/admin/users/${user.id}/export`)).json(),
    api.get("/admin/staff?page_size=100"),
  ]);
  const others = staff.items.filter((s) => s.role === "staff" && s.is_active && s.id !== user.id);
  if (data.owned_classes.length && !others.length) {
    return h("div", { class: "card stack" },
      h("h2", {}, `Classes owned by ${user.username}`),
      h("p", {}, data.owned_classes.map((c) => c.class_name).join(", ")),
      h("p", { class: "muted" }, "There is no other active teacher to transfer to. Create one on the Staff page first."),
    );
  }
  const rows = data.owned_classes.map((c) => {
    const to = h("select", { class: "transfer-to", "aria-label": "New owner" }, others.map((s) => h("option", { value: s.id }, `${s.username} (${s.email})`)));
    const transfer = small("Transfer", (b) => {
      if (!confirm(`Make ${to.selectedOptions[0]?.textContent} the owner of ${c.class_name}? ${user.username} loses access to it.`)) return;
      busy(b, async () => {
        await api.post(`/admin/classes/${c.class_id}/transfer`, { new_owner_id: to.value });
        toast(`${c.class_name} transferred`);
        redraw();
        const card = await classesCard(user, redraw);
        b.closest(".card").replaceWith(card);
      });
    });
    return h("tr", {}, h("td", {}, c.class_name), h("td", {}, c.semester), h("td", {}, h("div", { class: "row nowrap" }, to, transfer)));
  });
  return h("div", { class: "card stack" },
    h("h2", {}, `Classes owned by ${user.username}`),
    rows.length ? table(["Class", "Semester", "Transfer to"], rows) : h("p", { class: "muted" }, "Owns no classes."),
  );
}

// ---- /admin/staff: the teacher accounts (GET and POST /admin/staff): create one, content rights,
// deactivate or reactivate, and the classes each one owns, with a transfer

export async function renderAdminStaff() {
  const search = h("input", { type: "search", placeholder: "Search email", "aria-label": "Search email" });
  const email = h("input", { type: "email", required: true });
  const username = h("input", { required: true, minlength: 3, maxlength: 30 });
  const content = h("input", { type: "checkbox" });
  const create = h("button", { class: "btn", type: "submit" }, "Create teacher");
  const list = h("div", {}, h("p", { class: "muted" }, "Loading…"));
  const detail = h("div", {});
  let owned = new Map();
  // the classes each teacher owns come from their export; read again only after a transfer
  const draw = async (full = false) => {
    const query = new URLSearchParams(search.value.trim() ? { email: search.value.trim() } : {});
    const staff = await allPages(`/admin/staff?${query}`);
    const missing = staff.filter((s) => s.role === "staff" && (full || !owned.has(s.id)));
    for (const [id, classes] of await Promise.all(missing.map(async (s) => {
      const exported = await (await api.download(`/admin/users/${s.id}/export`)).json();
      return [s.id, exported.owned_classes];
    }))) owned.set(id, classes);
    list.replaceChildren(staffTable(staff, owned, draw, detail));
  };
  let typing;
  search.addEventListener("input", () => {
    clearTimeout(typing);
    typing = setTimeout(() => draw().catch(showProblem(list)), 300);
  });
  const newTeacher = h("form", {
    class: "card stack",
    onsubmit: (event) => {
      event.preventDefault();
      busy(create, async () => {
        const made = await api.post("/admin/staff", { email: email.value.trim(), username: username.value.trim(), can_manage_content: content.checked });
        toast(`${made.username} created. The set-password email is in Mailpit (localhost:8025).`);
        email.value = "";
        username.value = "";
        content.checked = false;
        await draw();
      });
    },
  },
    h("h2", {}, "New teacher"),
    h("p", { class: "muted" }, "They get an email with a link to set their password (valid 3 days) and can't sign in before that."),
    h("div", { class: "row" }, h("label", {}, "Email", email), h("label", {}, "Username", username)),
    h("label", { class: "row" }, content, "Content rights (locations, clues, recordings)"),
    create,
  );
  mount(
    subnav("/admin/staff"),
    h("div", { class: "row page-head" }, h("h1", {}, "Staff"), h("div", { class: "head-search" }, search)),
    h("p", { class: "muted" }, "Teacher and admin accounts. Help with an account of any kind (email, password reset, details, deletion) is on Accounts."),
    detail,
    h("div", { class: "card" }, list),
    newTeacher,
  );
  await draw().catch(showProblem(list));
}

function showProblem(area) {
  return (error) => area.replaceChildren(h("p", { class: "muted" }, error.message));
}

// Teachers and admins, with the classes each teacher owns
function staffTable(staff, owned, redraw, detail) {
  return reportView({
    rows: staff,
    fileName: `staff ${new Date().toLocaleDateString("en-CA")}.csv`,
    empty: "No staff accounts match.",
    sortBy: "role",
    columns: [
      { key: "username", label: "Username" },
      { key: "email", label: "Email" },
      { key: "role", label: "Role", value: (s) => ROLES[s.role] },
      { key: "classes", label: "Classes owned", value: (s) => (owned.get(s.id) || []).map((c) => `${c.class_name} (${c.semester})`).join("; ") },
      { key: "can_manage_content", label: "Content rights", value: (s) => (s.role === "staff" ? yesNoText(s.can_manage_content) : "") },
      { key: "is_active", label: "Status", value: (s) => (s.is_active ? "Active" : "Deactivated") },
    ],
    toolbar: (selected) => staffActions(selected, redraw, detail),
    rowLabel: (s) => s.username,
  });
}
