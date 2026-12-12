import { ApiError, api, signedIn, whenSignedOut } from "./api.js";
import { renderAdminStaff, renderAdminUsers } from "./admin.js";
import { renderContent, renderContentImport, renderContentLocations } from "./content.js";
import { renderGame, renderSummary } from "./game.js";
import { badgeIcon, uiIcon } from "./icons.js";
import { renderClass, renderClasses } from "./teacher.js";
import { bilingualBlock, busy, formatDate, h, mount, percent, showError, toast } from "./ui.js";

// Routes follow the spec's route table, behind a hash so one page serves them all
const ROUTES = [
  [/^\/login$/, renderLogin, "public"],
  [/^\/register$/, renderRegister, "public"],
  [/^\/home$/, renderHome, "student"],
  [/^\/join$/, renderJoin, "student"],
  [/^\/play\/new$/, renderNewGame, "student"],
  [/^\/play\/([\w-]+)\/summary$/, (id) => renderSummary(id), "student"],
  [/^\/play\/([\w-]+)$/, (id) => renderGame(id), "student"],
  [/^\/leaderboard$/, renderLeaderboard, "student"],
  [/^\/history$/, renderHistory, "student"],
  [/^\/profile$/, renderProfile, "any"],
  // staff, and students who assist a class (TAs are usually students)
  [/^\/teach\/classes$/, renderClasses, "teach"],
  [/^\/teach\/classes\/([\w-]+)$/, (id) => renderClass(id), "teach"],
  [/^\/content$/, renderContent, "content"],
  [/^\/content\/locations$/, () => renderContentLocations(), "content"],
  [/^\/content\/locations\/([\w-]+)$/, (id) => renderContentLocations(id), "content"],
  [/^\/content\/import$/, renderContentImport, "content"],
  [/^\/admin\/users$/, renderAdminUsers, "admin"],
  [/^\/admin\/staff$/, renderAdminStaff, "admin"],
];

export const DIFFICULTIES = { 1: "Basic", 2: "Advancing", 3: "Challenging" };
export const LANGUAGES = { ja: "Japanese", zh: "Chinese", fr: "French", de: "German", ko: "Korean", es: "Spanish" };

let profile = null;

export function go(path) {
  location.hash = `#${path}`;
}

export async function me(refresh = false) {
  if (!profile || refresh) {
    const fresh = await api.get("/me/profile");
    if (fresh.role === "staff") fresh.can_manage_content = await hasContentRights();
    profile = fresh;
  }
  return profile;
}

// The profile doesn't say whether a teacher has content rights. An empty new location is refused
// with 403 without them and with 422 (nothing saved) with them, so the page asks that once.
async function hasContentRights() {
  try {
    await api.post("/content/locations", {});
    return true;
  } catch (error) {
    if (error instanceof ApiError && (error.status === 403 || error.status === 422)) return error.status === 422;
    throw error;
  }
}

// The language the student plays in: the current class's, else the Practice language
export function playLanguage(p) {
  return p.classes.find((c) => c.id === p.current_class_id)?.language || p.preferred_language || "ja";
}

const HOMES = { student: "/home", staff: "/teach/classes", admin: "/admin/users" };

function homeFor(p) {
  return HOMES[p.role] || "/home";
}

function renderNav(p) {
  const nav = document.getElementById("nav");
  document.body.classList.toggle("teach", p?.role === "staff" || p?.role === "admin");
  if (!p) {
    nav.replaceChildren();
    return;
  }
  const links =
    p.role === "staff"
      ? [h("a", { href: "#/teach/classes" }, "Classes"), p.can_manage_content && h("a", { href: "#/content" }, "Content")].filter(Boolean)
      : p.role === "admin"
      ? [h("a", { href: "#/admin/users" }, "Accounts"), h("a", { href: "#/admin/staff" }, "Staff")]
      : [
          h("a", { href: "#/home", "aria-label": "Home", title: "Home" }, uiIcon("home")),
          h("a", { href: "#/leaderboard" }, "Leaderboard"),
          h("a", { href: "#/history" }, "History"),
        ];
  nav.replaceChildren(...links, accountMenu(p));
  // a student who assists a class also gets the class pages
  if (p.role === "student") {
    api.get("/teacher/classes").then((classes) => {
      if (classes.length) nav.insertBefore(h("a", { href: "#/teach/classes" }, "Teaching"), nav.lastElementChild);
    }, (error) => console.warn(error));
  }
}

// The account icon opens a small menu: the profile page and Log out
function accountMenu(p) {
  const menu = h("div", { class: "menu", hidden: true },
    h("p", { class: "menu-name" }, p.username),
    h("a", { href: "#/profile" }, "Profile"),
    h("button", { onclick: logOut }, "Log out"),
  );
  const toggle = h("button", { "aria-label": "Account", title: "Account", "aria-haspopup": "menu" }, uiIcon("account"));
  toggle.addEventListener("click", (event) => {
    event.stopPropagation();
    menu.hidden = !menu.hidden;
  });
  return h("div", { class: "account" }, toggle, menu);
}

// Any click outside the toggle, a menu item included, closes the menu
document.addEventListener("click", () => {
  for (const menu of document.querySelectorAll("#nav .menu")) menu.hidden = true;
});

async function logOut() {
  await api.logout();
  profile = null;
  go("/login");
}

// Pages opened from an email link, signed in or not; each reads the token from the link
const LINK_PAGES = {
  "/forgot-password": () => renderForgotPassword(),
  "/reset-password": (token) => renderNewPassword(token, "/auth/reset-password", "Reset your password"),
  "/set-password": (token) => renderNewPassword(token, "/auth/set-password", "Set your password"),
  "/verify-email": (token) => renderVerifyEmail(token),
  "/resend-verification": () => renderResendVerification(),
};

// Email links point at /reset-password?token=... (APP_BASE_URL); the page routes behind #
if (LINK_PAGES[location.pathname] && location.search) {
  history.replaceState(null, "", `/#${location.pathname}${location.search}`);
}

async function route() {
  const [path, query] = (location.hash.slice(1) || "/").split("?");
  if (LINK_PAGES[path]) {
    if (!signedIn()) renderNav(null);
    return LINK_PAGES[path](new URLSearchParams(query).get("token"));
  }
  if (!signedIn()) {
    renderNav(null);
    if (path === "/register") return renderRegister();
    return path === "/login" ? renderLogin() : go("/login");
  }
  let p;
  try {
    p = await me();
  } catch (error) {
    showError(error);
    return;
  }
  renderNav(p);
  for (const [pattern, render, area] of ROUTES) {
    const match = path.match(pattern);
    if (!match) continue;
    if (area === "public") return go(homeFor(p));
    // the content pages are for teachers with content rights only
    const allowed =
      area === "any" ||
      area === p.role ||
      (area === "teach" && p.role !== "admin") ||
      (area === "content" && p.role === "staff" && p.can_manage_content);
    if (!allowed) return go(homeFor(p));
    return render(...match.slice(1));
  }
  go(homeFor(p));
}

whenSignedOut(() => {
  profile = null;
  go("/login");
});
window.addEventListener("hashchange", route);
route();

// ---- public pages (English: the language isn't known yet, spec Localisation)

function renderLogin() {
  const email = h("input", { type: "email", required: true, autocomplete: "username" });
  const password = h("input", { type: "password", required: true, autocomplete: "current-password" });
  const submit = h("button", { class: "btn big", type: "submit" }, "Log in");
  mount(
    h("h1", {}, "Log in"),
    h("form", {
      class: "card stack",
      onsubmit: (event) => {
        event.preventDefault();
        busy(submit, async () => {
          await api.login(email.value, password.value);
          const p = await me(true);
          go(homeFor(p));
        });
      },
    }, h("label", {}, "Email", email), h("label", {}, "Password", password), submit),
    h("p", { class: "muted" }, h("a", { href: "#/forgot-password" }, "Forgot your password?")),
    h("p", { class: "muted" }, "No account yet? ", h("a", { href: "#/register" }, "Register")),
    h("p", { class: "muted" }, h("a", { href: "#/resend-verification" }, "Didn't get the verification email?")),
  );
}

// Same answer whether or not the address has an account, as for forgot-password
function renderResendVerification() {
  const email = h("input", { type: "email", required: true, autocomplete: "username" });
  const submit = h("button", { class: "btn big", type: "submit" }, "Send the link again");
  const sent = h("div", {});
  mount(
    h("h1", {}, "Verify your email"),
    h("form", {
      class: "card stack",
      onsubmit: (event) => {
        event.preventDefault();
        busy(submit, async () => {
          await api.post("/auth/resend-verification", { email: email.value.trim() });
          sent.replaceChildren(h("p", { class: "card" }, "If this email has an unverified account, a new link is on its way."));
        });
      },
    }, h("label", {}, "Email", email), submit),
    sent,
    h("p", { class: "muted" }, h("a", { href: signedIn() ? "#/" : "#/login" }, "Back")),
  );
}

// The API gives the same answer whether or not the address has an account
function renderForgotPassword() {
  const email = h("input", { type: "email", required: true, autocomplete: "username" });
  const submit = h("button", { class: "btn big", type: "submit" }, "Send reset link");
  const sent = h("div", {});
  mount(
    h("h1", {}, "Forgot your password?"),
    h("form", {
      class: "card stack",
      onsubmit: (event) => {
        event.preventDefault();
        busy(submit, async () => {
          await api.post("/auth/forgot-password", { email: email.value.trim() });
          sent.replaceChildren(
            h("p", { class: "card" }, "If this email has an account, a reset link is on its way. It works for one hour."),
          );
        });
      },
    }, h("label", {}, "Email", email), submit),
    sent,
    h("p", { class: "muted" }, h("a", { href: "#/login" }, "Back to log in")),
  );
}

// Reset (from the reset email) and set (from the new-staff email) take the same form
function renderNewPassword(token, path, title) {
  const password = h("input", { type: "password", required: true, autocomplete: "new-password", minlength: 8 });
  const again = h("input", { type: "password", required: true, autocomplete: "new-password" });
  const submit = h("button", { class: "btn big", type: "submit" }, "Save password");
  mount(
    h("h1", {}, title),
    token
      ? h("form", {
          class: "card stack",
          onsubmit: (event) => {
            event.preventDefault();
            if (password.value !== again.value) return toast("The passwords don't match");
            busy(submit, async () => {
              await api.post(path, { token, new_password: password.value });
              toast("Password saved. Log in with it now.");
              go("/login");
            });
          },
        },
          h("label", {}, "New password (8 or more characters, a capital and a number)", password),
          h("label", {}, "New password again", again),
          submit,
        )
      : h("p", { class: "card muted" }, "This link has no token. Open the link from the email again."),
  );
}

async function renderVerifyEmail(token) {
  // a link works once: drop the token from the address, so a reload doesn't send it again
  history.replaceState(null, "", "#/verify-email");
  if (!token) {
    mount(h("h1", {}, "Verify your email"), h("p", { class: "card muted" }, "Open the link from the email to verify your address."));
    return;
  }
  mount(h("h1", {}, "Verify your email"), h("p", { class: "card muted" }, "Checking the link…"));
  try {
    await api.post("/auth/verify-email", { token });
    mount(h("h1", {}, "Email verified"), h("p", { class: "card" }, "Thanks, your email address is verified."),
      h("a", { class: "btn", href: signedIn() ? "#/home" : "#/login" }, "Continue"));
  } catch (error) {
    mount(h("h1", {}, "Verify your email"), h("p", { class: "card muted" }, error.message || "This link doesn't work any more."));
  }
}

function renderRegister() {
  const email = h("input", { type: "email", required: true });
  const username = h("input", { required: true, minlength: 3, maxlength: 30 });
  const password = h("input", { type: "password", required: true, autocomplete: "new-password" });
  const code = h("input", { placeholder: "Optional, e.g. K7PM-3QXD" });
  const submit = h("button", { class: "btn big", type: "submit" }, "Create account");
  mount(
    h("h1", {}, "Register"),
    h("form", {
      class: "card stack",
      onsubmit: (event) => {
        event.preventDefault();
        busy(submit, async () => {
          await api.post("/auth/register", {
            email: email.value,
            username: username.value,
            password: password.value,
            access_code: code.value.trim() || null,
          });
          await api.login(email.value, password.value);
          const p = await me(true);
          toast("Account created. A verification email was sent.");
          go(homeFor(p));
        });
      },
    },
      h("label", {}, "Email", email),
      h("label", {}, "Username", username),
      h("label", {}, "Password", password),
      h("label", {}, "Class access code", code),
      submit,
    ),
    h("p", { class: "muted" }, "Have an account? ", h("a", { href: "#/login" }, "Log in")),
  );
}

// ---- student pages

async function renderHome() {
  const p = await me(true);
  const language = playLanguage(p);
  let stats = null;
  let openGame = null;
  let achievements = null;
  try {
    stats = await api.get(`/me/engagement?language=${language}`);
  } catch (error) {
    showError(error);
  }
  try {
    openGame = await api.get("/games/current");
  } catch (error) {
    if (error.status !== 404) showError(error);
  }
  try {
    achievements = (await api.get(`/me/achievements?language=${language}`)).achievements;
  } catch (error) {
    // the card is left out; the rest of home still works
    console.warn(error);
  }
  const levelSpan = stats && stats.points_to_next_level !== null ? stats.total_points + stats.points_to_next_level : null;
  mount(
    h("div", { class: "row page-head" },
      h("h1", {}, `Hi, ${p.username}`),
      h("button", { class: "btn ghost small", onclick: () => go("/join") }, "Join a class"),
    ),
    h("div", { class: "card" },
      classSwitcher(p, openGame),
      stats &&
        h("div", { class: "stats3", style: "margin-top: 12px" },
          h("div", { class: "stat" }, h("span", { class: "muted" }, "Level"), h("b", {}, stats.level)),
          h("div", { class: "stat" }, h("span", { class: "muted" }, "Points"), h("b", {}, stats.total_points)),
          h("div", { class: "stat" }, h("span", { class: "muted" }, "Streak"), h("b", {}, `${stats.current_streak_days} days`)),
        ),
      levelSpan &&
        h("div", { style: "margin-top: 12px" },
          h("div", { class: "progress" }, h("i", { style: `width: ${Math.round((stats.total_points / levelSpan) * 100)}%` })),
          h("p", { class: "muted" }, `${stats.points_to_next_level} points to the next level`),
        ),
    ),
    openGame
      ? h("button", { class: "btn big home-play", onclick: () => go(`/play/${openGame.session_id}`) }, "Resume game")
      : h("button", { class: "btn big home-play", onclick: () => go("/play/new") }, "Start a game"),
    invitationsCard(() => renderHome()),
    stats && challengesCard(stats.daily_challenges),
    achievements && allBadgesCard(achievements),
  );
}

// TA invitations the account can still answer (staff and students); nothing when there are none
export function invitationsCard(redraw) {
  const card = h("div", {});
  api.get("/me/invitations").then((items) => {
    if (!items.length) return;
    card.replaceChildren(
      h("div", { class: "card stack" },
        h("h2", {}, "Teaching assistant invitations"),
        items.map((invite) => {
          const answer = (verb) => (event) => busy(event.currentTarget, async () => {
            await api.post(`/me/invitations/${invite.id}/${verb}`, {});
            if (verb === "decline") {
              toast("Invitation declined");
              return redraw();
            }
            toast(`You now assist ${invite.class_name}`);
            go(`/teach/classes/${invite.class_id}`);
          });
          return h("div", { class: "row", style: "justify-content: space-between" },
            h("span", {}, h("b", {}, invite.class_name), h("span", { class: "muted" }, ` · answer by ${formatDate(invite.expires_at)}`)),
            h("span", { class: "row" },
              h("button", { class: "btn small", onclick: answer("accept") }, "Accept"),
              h("button", { class: "btn ghost small", onclick: answer("decline") }, "Decline"),
            ),
          );
        }),
      ),
    );
  }, (error) => console.warn(error));
  return card;
}

// Class switcher (spec: profile): the student's active classes, newest first, and Practice
function classSwitcher(p, openGame) {
  const locked = Boolean(openGame);
  const switchTo = (body) => busy(null, async () => {
    await api.patch("/me/profile", body);
    await renderHome();
  });
  const practiceLanguage = h("select", { disabled: locked, "aria-label": "Practice language" },
    Object.entries(LANGUAGES).map(([value, name]) => h("option", { value, selected: value === (p.preferred_language || "ja") }, name)),
  );
  const toPractice = () => switchTo({ current_class_id: null, preferred_language: practiceLanguage.value });
  const lockedNote = locked && h("p", { class: "muted" }, "Finish or quit your game to switch.");

  // One class (the usual case): a plain line, with Practice one tap away
  if (p.classes.length <= 1) {
    const only = p.classes[0];
    const onClass = Boolean(only && p.current_class_id === only.id);
    const name = only ? only.name : "your class";
    const line = onClass
      ? [h("b", {}, `Playing in: ${name}`), h("button", { class: "btn ghost small", disabled: locked, onclick: toPractice }, "Play Practice instead")]
      : [
          h("b", {}, "Playing in: Practice"),
          practiceLanguage,
          only && h("button", { class: "btn ghost small", disabled: locked, onclick: () => switchTo({ current_class_id: only.id }) }, `Back to ${name}`),
        ];
    if (!onClass) practiceLanguage.addEventListener("change", toPractice);
    return h("div", { class: "stack" }, h("div", { class: "row", style: "justify-content: space-between" }, ...line), lockedNote);
  }

  // Several classes: a dropdown
  const select = h("select", { disabled: locked, "aria-label": "Playing in" },
    p.classes.map((c) => h("option", { value: c.id, selected: c.id === p.current_class_id }, `${c.name} (${LANGUAGES[c.language]})`)),
    h("option", { value: "practice", selected: !p.current_class_id }, "Practice"),
  );
  const practiceField = h("span", { hidden: Boolean(p.current_class_id) }, practiceLanguage);
  select.addEventListener("change", () => {
    practiceField.hidden = select.value !== "practice";
    if (select.value === "practice") toPractice();
    else switchTo({ current_class_id: select.value });
  });
  practiceLanguage.addEventListener("change", toPractice);
  return h("div", { class: "stack" },
    h("div", { class: "row" }, h("span", { class: "muted" }, "Playing in"), select, practiceField),
    lockedNote,
  );
}

export function challengesCard(daily) {
  if (!daily || !daily.challenges.length) return null;
  return h("div", { class: "card" },
    h("h2", {}, "Today's challenges"),
    h("div", { class: "stack" },
      daily.challenges.map((c) =>
        h("div", { class: "challenge" },
          h("div", { class: "row", style: "justify-content: space-between" },
            h("span", {}, challengeLabel(c.description_key), h("span", { class: "muted" }, ` +${c.reward_points}`)),
            h("span", { class: c.completed ? "pill ok" : "pill" }, c.completed ? "Done" : `${c.progress_current}/${c.progress_required}`),
          ),
          h("div", { class: "progress" }, h("i", { style: `width: ${Math.min(100, (c.progress_current / c.progress_required) * 100)}%` })),
        ),
      ),
    ),
  );
}

// complete_3_basic_locations -> "Complete 3 Basic locations"
function challengeLabel(key) {
  const match = /^complete_(\d+)_(?:(basic|advancing|challenging)_)?locations?$/.exec(key);
  if (!match) return key.replaceAll("_", " ");
  const [, count, level] = match;
  const kind = level ? `${level[0].toUpperCase()}${level.slice(1)} ` : "";
  return `Complete ${count} ${kind}location${count === "1" ? "" : "s"}`;
}

// Achievement names and conditions from the spec (Achievements)
const BADGES = {
  first_step: ["First Step", "Complete 1 location"],
  starter: ["Starter", "Complete 5 locations"],
  explorer: ["Explorer", "Complete 20 locations"],
  campus_master: ["Campus Master", "Complete every playable location in this language"],
  week_warrior: ["Week Warrior", "7-day streak"],
  challenge_master: ["Challenge Master", "Complete 10 Challenging locations"],
  perfect_session: ["Perfect Session", "Complete all 5 locations of a game, none failed or skipped"],
};

function badgeLabel(key) {
  return BADGES[key] || [key.split("_").map((w) => w[0].toUpperCase() + w.slice(1)).join(" "), ""];
}

export function badgesCard(badges, title) {
  return h("div", { class: "card" },
    h("h2", {}, title),
    badges.length
      ? h("div", { class: "stack" },
          badges.map((b) => {
            const [name, condition] = badgeLabel(b.achievement_key);
            return h("div", { class: "row", style: "justify-content: space-between" },
              h("span", { class: "row" }, badgeIcon(b.achievement_key), h("span", { class: "pill ok" }, name)),
              condition ? h("span", { class: "muted" }, condition) : h("span", { class: "badge-date" }, earnedMonth(b.unlocked_at)),
            );
          }),
        )
      : h("p", { class: "muted" }, "No badges yet"),
  );
}

// "Dec 2026" in the browser's language: a badge shows only the month it was earned
function earnedMonth(value) {
  return new Date(value).toLocaleDateString(undefined, { year: "numeric", month: "short" });
}

// Every badge for the language: earned ones lit with the month, the others dimmed with progress
function allBadgesCard(achievements) {
  const earned = achievements.filter((a) => a.unlocked).length;
  return h("div", { class: "card" },
    h("h2", {}, `Badges · ${earned} of ${achievements.length}`),
    h("div", { class: "badges" },
      achievements.map((a) => {
        const [name, condition] = badgeLabel(a.achievement_key);
        const detail = a.unlocked
          ? h("span", { class: "badge-date" }, earnedMonth(a.unlocked_at))
          : a.progress
            ? `${Math.min(a.progress.current, a.progress.required)} / ${a.progress.required}`
            : "Locked";
        // the condition shows on hover, or on tap on a phone
        const toggle = (event) => event.currentTarget.classList.toggle("open");
        return h("div", { class: a.unlocked ? "badge" : "badge locked", tabindex: 0, onclick: toggle },
          badgeIcon(a.achievement_key),
          h("b", {}, name),
          a.unlocked ? detail : h("span", { class: "muted" }, detail),
          condition && h("span", { class: "badge-tip", role: "tooltip" }, condition),
        );
      }),
    ),
  );
}

function renderJoin() {
  const code = h("input", { required: true, placeholder: "K7PM-3QXD", autocapitalize: "characters" });
  const submit = h("button", { class: "btn big", type: "submit" }, "Join");
  mount(
    h("h1", {}, "Join a class"),
    h("form", {
      class: "card stack",
      onsubmit: (event) => {
        event.preventDefault();
        busy(submit, async () => {
          const joined = await api.post("/me/classes/join", { access_code: code.value.trim() });
          await me(true);
          toast(`Joined a ${LANGUAGES[joined.language]} class`);
          go("/home");
        });
      },
    }, h("label", {}, "Access code from your teacher", code), submit),
  );
}

const PERMISSIONS_KEY = "hunt-demo-permissions-asked";

async function askPermissions() {
  // Location: a single read is enough to trigger the prompt
  await new Promise((resolve) => navigator.geolocation.getCurrentPosition(resolve, resolve, { timeout: 10000 }));
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
    stream.getTracks().forEach((track) => track.stop());
  } catch {
    toast("Camera access is needed for Stage 2. Allow it in your browser settings.");
  }
  try {
    localStorage.setItem(PERMISSIONS_KEY, "1");
  } catch {
    // asked again next time
  }
}

async function renderNewGame() {
  const p = await me(true);
  let asked = false;
  try {
    asked = Boolean(localStorage.getItem(PERMISSIONS_KEY));
  } catch {
    asked = false;
  }
  if (!asked) {
    const allow = h("button", { class: "btn big" }, "Allow location and camera");
    allow.addEventListener("click", () => busy(allow, async () => {
      await askPermissions();
      renderNewGame();
    }));
    mount(h("h1", {}, "Before you play"), bilingualBlock("permissions"), allow);
    return;
  }
  const difficulty = h("select", {}, [1, 2, 3].map((value) => h("option", { value }, DIFFICULTIES[value])));
  const mode = h("select", {},
    p.current_class_id && h("option", { value: "class" }, "My class"),
    h("option", { value: "practice" }, "Practice"),
  );
  const language = h("select", {}, Object.entries(LANGUAGES).map(([value, name]) => h("option", { value, selected: value === playLanguage(p) }, name)));
  const languageField = h("label", { hidden: Boolean(p.current_class_id) }, "Practice language", language);
  mode.addEventListener("change", () => (languageField.hidden = mode.value === "class"));
  const start = h("button", { class: "btn big", type: "submit" }, "Start");
  mount(
    h("h1", {}, "New game"),
    h("form", {
      class: "card stack",
      onsubmit: (event) => {
        event.preventDefault();
        busy(start, async () => {
          const body = { difficulty: Number(difficulty.value) };
          if (mode.value === "class") body.class_id = p.current_class_id;
          else body.language = language.value;
          try {
            const game = await api.post("/games", body);
            go(`/play/${game.session_id}`);
          } catch (error) {
            if (error.code === "SESSION_ALREADY_OPEN" && error.details[0]) {
              toast("You already have a game open. Resuming it.");
              go(`/play/${error.details[0].session_id}`);
              return;
            }
            throw error;
          }
        });
      },
    }, h("label", {}, "Mode", mode), languageField, h("label", {}, "Difficulty", difficulty), start),
  );
}

async function renderLeaderboard(classId) {
  const p = await me(true);
  if (!p.classes.length) {
    mount(h("h1", {}, "Leaderboard"), h("p", { class: "card muted" }, "Join a class to see its leaderboard."));
    return;
  }
  // the current class by default; a student in several classes can look at any of them
  const shown = p.classes.find((c) => c.id === classId) || p.classes.find((c) => c.id === p.current_class_id) || p.classes[0];
  const picker = p.classes.length > 1
    ? h("select", { "aria-label": "Class" }, p.classes.map((c) => h("option", { value: c.id, selected: c.id === shown.id }, c.name)))
    : null;
  picker?.addEventListener("change", () => renderLeaderboard(picker.value));
  const head = h("div", { class: "stack", style: "gap: 4px; margin-bottom: 14px" },
    h("h1", { style: "margin-bottom: 0" }, "Leaderboard"),
    picker || h("p", { class: "muted" }, `${shown.name} · ${LANGUAGES[shown.language]}`),
  );
  try {
    const board = await api.get(`/classes/${shown.id}/leaderboard?page_size=50`);
    mount(head, leaderboardTable(board.items));
  } catch (error) {
    mount(head);
    showError(error);
  }
}

export function leaderboardTable(items) {
  return h("div", { class: "card table-wrap" },
    h("table", {},
      h("thead", {}, h("tr", {}, h("th", {}, "#"), h("th", {}, "Student"), h("th", {}, "Points"))),
      h("tbody", {},
        items.map((row) =>
          h("tr", { style: row.is_me ? "font-weight: 700" : null }, h("td", {}, row.rank), h("td", {}, row.username + (row.is_me ? " (you)" : "")), h("td", {}, row.total_points)),
        ),
      ),
    ),
    !items.length && h("p", { class: "muted" }, "No points yet"),
  );
}

async function renderHistory() {
  const [history, statistics] = await Promise.all([api.get("/me/games?page_size=20"), api.get("/me/statistics")]);
  mount(
    h("h1", {}, "Game history"),
    statisticsCard(statistics),
    history.items.length
      ? history.items.map((game) =>
          h("div", { class: "card" },
            h("div", { class: "row", style: "justify-content: space-between" },
              h("b", {}, `${game.total_score} points`),
              h("span", { class: game.state === "completed" ? "pill ok" : "pill warn" }, game.end_reason || game.state),
            ),
            h("p", { class: "muted" }, `${LANGUAGES[game.language]} · ${DIFFICULTIES[game.difficulty]} · ${game.locations_completed} locations completed`),
            h("p", { class: "muted" }, formatDate(game.ended_at)),
            h("a", { href: `#/play/${game.session_id}/summary` }, "Summary"),
          ),
        )
      : h("p", { class: "card muted" }, "No finished games yet"),
  );
}

// Personal statistics: one row per language and difficulty the student has played
function statisticsCard(rows) {
  if (!rows.length) return null;
  return h("div", { class: "card" },
    h("h2", {}, "My statistics"),
    h("div", { class: "table-wrap" },
      h("table", {},
        h("thead", {}, h("tr", {}, ["Language", "Level", "Locations completed", "Completion rate", "Average time"].map((c) => h("th", {}, c)))),
        h("tbody", {},
          rows.map((r) =>
            h("tr", {}, [
              LANGUAGES[r.language],
              DIFFICULTIES[r.difficulty],
              r.locations_completed,
              percent(r.completion_rate),
              r.average_time_seconds === null ? "—" : `${Math.round(r.average_time_seconds / 60)} min`,
            ].map((v) => h("td", {}, v))),
          ),
        ),
      ),
    ),
  );
}

// ---- /profile: account details, the student's classes, the Practice language and the password

async function renderProfile() {
  const p = await me(true);
  let openGame = null;
  if (p.role === "student") {
    try {
      openGame = await api.get("/games/current");
    } catch (error) {
      if (error.status !== 404) showError(error);
    }
  }
  mount(
    h("h1", {}, "Profile"),
    h("div", { class: "card stack" },
      h("h2", {}, "Account"),
      h("div", { class: "facts" },
        h("span", { class: "muted" }, "Username"), h("b", {}, p.username),
        h("span", { class: "muted" }, "Email"), h("b", {}, p.email),
      ),
    ),
    p.role === "student" && classesCard(p, openGame),
    p.role === "student" && practiceCard(p, openGame),
    passwordCard(),
    h("button", { class: "btn ghost", onclick: logOut }, "Log out"),
  );
}

function classesCard(p, openGame) {
  const locked = Boolean(openGame);
  const rows = p.classes.map((c) => {
    const current = c.id === p.current_class_id;
    const play = h("button", { class: "btn ghost small", disabled: locked }, "Play in this class");
    play.addEventListener("click", () => busy(play, async () => {
      await api.patch("/me/profile", { current_class_id: c.id });
      toast(`Playing in ${c.name}`);
      renderProfile();
    }));
    const leave = h("button", { class: "btn ghost small" }, "Leave");
    leave.addEventListener("click", () => {
      if (!confirm(`Leave ${c.name}? Your open game in this class ends. You can join again with an access code.`)) return;
      busy(leave, async () => {
        await api.post(`/me/classes/${c.id}/leave`, {});
        toast(`You left ${c.name}`);
        renderProfile();
      });
    });
    return h("div", { class: "row class-row" },
      h("div", { class: "stack", style: "gap: 2px; margin-right: auto" },
        h("b", {}, c.name),
        h("span", { class: "muted" }, `${LANGUAGES[c.language]} · joined ${formatDate(c.joined_at)}`),
      ),
      current ? h("span", { class: "pill ok" }, "Playing here") : play,
      leave,
    );
  });
  return h("div", { class: "card stack" },
    h("div", { class: "row", style: "justify-content: space-between" },
      h("h2", { style: "margin: 0" }, "My classes"),
      h("button", { class: "btn ghost small", onclick: () => go("/join") }, "Join a class"),
    ),
    rows.length ? rows : h("p", { class: "muted" }, "You aren't in a class. Ask your teacher for an access code."),
    locked && h("p", { class: "muted" }, "Finish or quit your game to switch classes."),
  );
}

function practiceCard(p, openGame) {
  const locked = Boolean(openGame);
  const language = h("select", { disabled: locked, "aria-label": "Practice language" },
    Object.entries(LANGUAGES).map(([value, name]) => h("option", { value, selected: value === (p.preferred_language || "ja") }, name)),
  );
  const practice = h("button", { class: "btn ghost small", disabled: locked }, p.current_class_id ? "Play Practice" : "Save");
  practice.addEventListener("click", () => busy(practice, async () => {
    await api.patch("/me/profile", { current_class_id: null, preferred_language: language.value });
    toast(`Playing Practice in ${LANGUAGES[language.value]}`);
    renderProfile();
  }));
  return h("div", { class: "card stack" },
    h("h2", {}, "Practice"),
    h("p", { class: "muted" }, "Practice games count for your own level and badges, not for a class."),
    h("div", { class: "row" }, language, practice, !p.current_class_id && h("span", { class: "pill ok" }, "Playing Practice")),
  );
}

function passwordCard() {
  const current = h("input", { type: "password", required: true, autocomplete: "current-password" });
  const next = h("input", { type: "password", required: true, autocomplete: "new-password", minlength: 8 });
  const again = h("input", { type: "password", required: true, autocomplete: "new-password" });
  const submit = h("button", { class: "btn", type: "submit" }, "Change password");
  // collapsed until the student opens it, so the profile stays short on a phone
  const form = h("form", {
    class: "stack",
    onsubmit: (event) => {
      event.preventDefault();
      if (next.value !== again.value) return toast("The new passwords don't match");
      busy(submit, async () => {
        await api.post("/me/password", { current_password: current.value, new_password: next.value });
        event.target.reset();
        panel.open = false;
        toast("Password changed. Other devices are signed out.");
      });
    },
  },
    h("label", {}, "Current password", current),
    h("label", {}, "New password (8 or more characters, a capital and a number)", next),
    h("label", {}, "New password again", again),
    submit,
  );
  const panel = h("details", { class: "card collapsible" }, h("summary", {}, "Change password"), form);
  return panel;
}
