import { api } from "./api.js";
import { busy, formatDate, h, mount, toast } from "./ui.js";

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

// ---- /admin/users: find any account, then fix its email, send a reset link, export or delete it

export function renderAdminUsers() {
  const q = h("input", { type: "search", placeholder: "Email or username contains… (empty: everyone)" });
  const search = h("button", { class: "btn", type: "submit" }, "Search");
  const list = h("div", {});
  const detail = h("div", {});
  const draw = () =>
    busy(search, async () => {
      // q is required and matches addresses too, so "@" lists every account
      const query = new URLSearchParams({ q: q.value.trim() || "@", page_size: 100 });
      const page = await api.get(`/admin/users?${query}`);
      list.replaceChildren(usersTable(page, draw, detail));
    });
  mount(
    subnav("/admin/users"),
    h("h1", {}, "Accounts"),
    h("form", {
      class: "card row",
      onsubmit: (event) => {
        event.preventDefault();
        draw();
      },
    }, q, search),
    detail,
    h("div", { class: "card" }, list),
  );
  draw();
}

function usersTable(page, redraw, detail) {
  if (!page.items.length) return h("p", { class: "muted" }, "No accounts match.");
  const rows = page.items.map((u) => {
    const staff = u.role === "staff";
    return h("tr", {},
      h("td", {}, h("b", {}, u.username), u.is_active ? "" : h("span", { class: "pill bad", style: "margin-left: 6px" }, "deactivated")),
      h("td", {}, u.email),
      h("td", {}, u.role),
      h("td", {}, yesNo(u.email_verified_at)),
      h("td", {}, staff ? yesNo(u.can_manage_content) : "—"),
      h("td", {}, formatDate(u.last_login_at)),
      h("td", { class: "row" }, u.role === "admin" ? h("span", { class: "muted" }, "—") : [
        small("Edit email", (b) => editEmail(u, b, redraw)),
        staff && small(u.can_manage_content ? "Remove content rights" : "Give content rights", (b) => busy(b, async () => {
          await api.patch(`/admin/users/${u.id}`, { can_manage_content: !u.can_manage_content });
          toast(`Content rights ${u.can_manage_content ? "removed from" : "given to"} ${u.username}`);
          redraw();
        })),
        small("Send reset link", (b) => busy(b, async () => {
          await api.post(`/admin/users/${u.id}/reset-link`, {});
          toast(`Reset email queued for ${u.email} (Mailpit, localhost:8025)`);
        })),
        small("Export data", (b) => busy(b, () => exportUser(u))),
        staff && small("Classes", (b) => busy(b, async () => detail.replaceChildren(await classesCard(u, redraw)))),
        small("Delete", (b) => deleteUser(u, b, redraw)),
      ]),
    );
  });
  return h("div", { class: "stack" },
    h("p", { class: "muted" }, `${page.total} account${page.total === 1 ? "" : "s"}`),
    table(["Username", "Email", "Role", "Verified", "Content rights", "Last login", ""], rows),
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

async function exportUser(user) {
  const response = await api.download(`/admin/users/${user.id}/export`);
  const blob = await response.blob();
  const link = h("a", { href: URL.createObjectURL(blob), download: `user-${user.id}.json` });
  document.body.append(link);
  link.click();
  link.remove();
  toast(`Exported ${user.username}'s data`);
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
  const rows = data.owned_classes.map((c) => {
    const to = h("select", { "aria-label": "New owner" }, others.map((s) => h("option", { value: s.id }, `${s.username} (${s.email})`)));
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
    return h("tr", {}, h("td", {}, c.class_name), h("td", {}, c.semester), h("td", { class: "row" }, to, transfer));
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
      h("td", {}, formatDate(s.last_login_at)),
      h("td", {}, action),
    );
  });
  return table(["Username", "Email", "Role", "Content rights", "Status", "Last login", ""], rows);
}
