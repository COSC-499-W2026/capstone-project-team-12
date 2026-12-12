import { api } from "./api.js";
import { DIFFICULTIES, LANGUAGES } from "./app.js";
import { capital, day, dayTime, reportView, saveFile, yesNoText } from "./report.js";
import { busy, h, mount, toast } from "./ui.js";

// Admin pages (spec 6, A23-A26): account lookup and support for any role, staff accounts, class
// transfer and privacy (export, delete). Every change is recorded in the admin audit log.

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

function yesNo(value) {
  return value ? h("span", { class: "pill ok" }, "Yes") : h("span", { class: "muted" }, "No");
}

function small(label, action) {
  const button = h("button", { class: "btn ghost small", type: "button" }, label);
  button.addEventListener("click", () => action(button));
  return button;
}

// ---- /admin/users: find accounts by text, role, status, class or teacher; fix an email, send a
// reset link, see an account's details, delete it; download the list for Excel

const ROLES = { student: "Student", staff: "Teacher", admin: "Admin" };

export function renderAdminUsers() {
  const q = h("input", { type: "search", placeholder: "Email or username contains…" });
  const role = select("Role", { "": "All roles", student: "Students", staff: "Teachers", admin: "Admins" });
  const status = select("Status", { "": "Active and deactivated", active: "Active", deactivated: "Deactivated" });
  const classFilter = select("Class", { "": "All classes" });
  const teacherFilter = select("Teacher", { "": "All teachers" });
  classFilter.disabled = true;
  teacherFilter.disabled = true;
  const search = h("button", { class: "btn", type: "submit" }, "Search");
  const loadClasses = h("button", { class: "btn ghost small", type: "button" }, "Load classes for the class and teacher filters");
  const list = h("div", {});
  const detail = h("div", {});
  let accounts = [];
  // user id -> [{ id, name, as }], once loaded
  let classesOf = null;

  const show = () => {
    const wantClass = classFilter.value;
    const teacher = teacherFilter.value;
    const teacherClasses = new Set(teacher && classesOf ? classesOf.get(teacher).filter((c) => c.as === "Owner").map((c) => c.id) : []);
    const rows = accounts.filter((u) =>
      (!role.value || u.role === role.value) &&
      (!status.value || (status.value === "active") === u.is_active) &&
      (!wantClass || (classesOf.get(u.id) || []).some((c) => c.id === wantClass)) &&
      (!teacher || u.id === teacher || (classesOf.get(u.id) || []).some((c) => teacherClasses.has(c.id))),
    );
    list.replaceChildren(usersReport(rows, classesOf, draw, detail));
  };
  const draw = () =>
    busy(search, async () => {
      // q is required and matches addresses too, so "@" lists every account
      accounts = await allPages(`/admin/users?${new URLSearchParams({ q: q.value.trim() || "@" })}`);
      show();
    });
  [role, status, classFilter, teacherFilter].forEach((s) => s.addEventListener("change", show));
  loadClasses.addEventListener("click", () => busy(loadClasses, async () => {
    classesOf = await loadAccountClasses(accounts);
    const classes = new Map();
    for (const held of classesOf.values()) for (const c of held) classes.set(c.id, c.name);
    classFilter.replaceChildren(h("option", { value: "" }, "All classes"), ...[...classes].map(([id, name]) => h("option", { value: id }, name)));
    const teachers = accounts.filter((u) => u.role === "staff");
    teacherFilter.replaceChildren(h("option", { value: "" }, "All teachers"), ...teachers.map((t) => h("option", { value: t.id }, t.username)));
    classFilter.disabled = false;
    teacherFilter.disabled = false;
    loadClasses.hidden = true;
    show();
  }));

  mount(
    subnav("/admin/users"),
    h("h1", {}, "Accounts"),
    h("form", {
      class: "card stack",
      onsubmit: (event) => {
        event.preventDefault();
        draw();
      },
    },
      h("div", { class: "row" }, q, search),
      h("div", { class: "row" }, role, status, classFilter, teacherFilter),
      h("div", { class: "row" }, loadClasses, h("span", { class: "muted" }, "Reads each account's classes from its data export, so each one is recorded in the audit log.")),
    ),
    detail,
    h("div", { class: "card" }, list),
  );
  draw();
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

// The admin API has no class list, so each account's classes come from its export
async function loadAccountClasses(accounts) {
  const entries = await Promise.all(accounts.filter((u) => u.role !== "admin").map(async (u) => {
    const data = await (await api.download(`/admin/users/${u.id}/export`)).json();
    return [u.id, accountClasses(data)];
  }));
  return new Map(entries);
}

function accountClasses(data) {
  return [
    ...data.class_enrolments.map((c) => ({ id: c.class_id, name: c.class_name, semester: c.semester, as: "Student", from: c.joined_at, to: c.left_at, language: c.language, active: c.is_active })),
    ...data.ta_roles.map((c) => ({ id: c.class_id, name: c.class_name, semester: c.semester, as: "Teaching assistant", from: c.added_at, active: true })),
    ...data.owned_classes.map((c) => ({ id: c.class_id, name: c.class_name, semester: c.semester, as: "Owner", from: c.added_at, active: true })),
  ];
}

function usersReport(rows, classesOf, redraw, detail) {
  const columns = [
    { key: "username", label: "Username" },
    { key: "email", label: "Email" },
    { key: "role", label: "Role", value: (u) => ROLES[u.role] },
    { key: "is_active", label: "Status", value: (u) => (u.is_active ? "Active" : "Deactivated") },
    { key: "email_verified_at", label: "Email verified", value: (u) => yesNoText(u.email_verified_at) },
    { key: "can_manage_content", label: "Content rights", value: (u) => (u.role === "staff" ? yesNoText(u.can_manage_content) : "") },
    { key: "created_at", label: "Account created", value: (u) => day(u.created_at) },
  ];
  if (classesOf) {
    columns.push({ key: "classes", label: "Classes", value: (u) => (classesOf.get(u.id) || []).map((c) => `${c.name} (${c.as})`).join("; ") });
  }
  return reportView({
    rows,
    columns,
    fileName: `accounts ${new Date().toLocaleDateString("en-CA")}.csv`,
    empty: "No accounts match.",
    actions: (u) => u.role === "admin" ? [] : [
      small("Details", (b) => busy(b, async () => {
        detail.replaceChildren(await detailsCard(u));
        detail.scrollIntoView({ behavior: "smooth" });
      })),
      small("Edit email", (b) => editEmail(u, b, redraw)),
      u.role === "staff" && small(u.can_manage_content ? "Remove content rights" : "Give content rights", (b) => busy(b, async () => {
        await api.patch(`/admin/users/${u.id}`, { can_manage_content: !u.can_manage_content });
        toast(`Content rights ${u.can_manage_content ? "removed from" : "given to"} ${u.username}`);
        redraw();
      })),
      small("Send reset link", (b) => busy(b, async () => {
        await api.post(`/admin/users/${u.id}/reset-link`, {});
        toast(`Reset email queued for ${u.email} (Mailpit, localhost:8025)`);
      })),
      u.role === "staff" && small("Classes", (b) => busy(b, async () => detail.replaceChildren(await classesCard(u, redraw)))),
      small("Delete", (b) => deleteUser(u, b, redraw)),
    ].filter(Boolean),
  });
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

// ---- /admin/staff: create a teacher (they set a password from the email), deactivate, reactivate

export async function renderAdminStaff() {
  const email = h("input", { type: "email", required: true });
  const username = h("input", { required: true, minlength: 3, maxlength: 30 });
  const content = h("input", { type: "checkbox" });
  const create = h("button", { class: "btn", type: "submit" }, "Create teacher");
  const list = h("div", {});
  const detail = h("div", {});
  const draw = async () => list.replaceChildren(staffTable(await api.get("/admin/staff?page_size=100"), draw, detail));
  mount(
    subnav("/admin/staff"),
    h("h1", {}, "Staff"),
    h("div", { class: "grid2" },
      h("form", {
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
        h("label", {}, "Email", email),
        h("label", {}, "Username", username),
        h("label", { class: "row" }, content, "Content rights (locations, clues, recordings)"),
        create,
      ),
      h("div", { class: "card stack" },
        h("h2", {}, "How it works"),
        h("p", { class: "muted" }, "A new teacher gets an email with a link to set their password (valid 3 days) and can't sign in before that. Deactivating signs a teacher out everywhere and keeps their classes."),
      ),
    ),
    detail,
    h("div", { class: "card" }, list),
  );
  await draw();
}

// Each teacher: content rights on or off, their classes (with a transfer), deactivate or reactivate
function staffTable(page, redraw, detail) {
  const rows = page.items.map((s) => {
    const action = s.role !== "staff"
      ? h("span", { class: "muted" }, "—")
      : h("div", { class: "row" },
          small(s.can_manage_content ? "Remove content rights" : "Give content rights", (b) => busy(b, async () => {
            await api.patch(`/admin/users/${s.id}`, { can_manage_content: !s.can_manage_content });
            toast(`Content rights ${s.can_manage_content ? "removed from" : "given to"} ${s.username}`);
            await redraw();
          })),
          small("Classes", (b) => busy(b, async () => detail.replaceChildren(await classesCard(s, redraw)))),
          small(s.is_active ? "Deactivate" : "Reactivate", (b) => {
            if (s.is_active && !confirm(`Deactivate ${s.username}? They are signed out everywhere and can't sign in.`)) return;
            busy(b, async () => {
              await api.post(`/admin/users/${s.id}/${s.is_active ? "deactivate" : "reactivate"}`, {});
              toast(`${s.username} ${s.is_active ? "deactivated" : "reactivated"}`);
              await redraw();
            });
          }),
        );
    return h("tr", {},
      h("td", {}, h("b", {}, s.username)),
      h("td", {}, s.email),
      h("td", {}, s.role),
      h("td", {}, s.role === "staff" ? yesNo(s.can_manage_content) : "—"),
      h("td", {}, s.is_active ? "Active" : h("span", { class: "pill bad" }, "Deactivated")),
      h("td", {}, action),
    );
  });
  return table(["Username", "Email", "Role", "Content rights", "Status", ""], rows);
}
