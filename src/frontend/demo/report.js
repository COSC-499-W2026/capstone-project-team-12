// Report tables: plain column names, a choice of columns and a download that Excel opens with the
// right characters. Used for every report a teacher or an admin can take away.
import { h } from "./ui.js";

// columns: [{ key, label, hidden, value(row), sort(row) }], hidden ones start unticked; value turns a
// row into the text shown and downloaded (default row[key]), sort into what it sorts by. sortBy
// names the column sorted at first. A click on a heading sorts by that column, a
// second click reverses it. toolbar(selected), if given, adds a tick box to each row and the
// buttons it returns above the table; they act on the ticked rows, named with rowLabel(row). With rows ticked, the download
// has only those rows.
export function reportView({ columns, rows, fileName, empty = "Nothing to show", toolbar, sortBy = null, rowLabel = () => "row" }) {
  if (!rows.length) return h("p", { class: "muted" }, empty);
  const chosen = new Set(columns.filter((c) => !c.hidden).map((c) => c.key));
  const selected = new Set();
  let sortKey = sortBy;
  let ascending = true;
  const text = (column, row) => {
    const value = column.value ? column.value(row) : row[column.key];
    return value === null || value === undefined || value === "" ? "—" : String(value);
  };
  // a column's own sort(row) first; numbers and ISO dates by their value; anything else by the
  // text shown
  const sortValue = (column, row) => {
    if (column.sort) return column.sort(row);
    const raw = row[column.key];
    if (typeof raw === "number" || (typeof raw === "string" && /^\d{4}-\d{2}-\d{2}/.test(raw))) return raw;
    const shown = text(column, row);
    return shown === "—" ? "" : shown;
  };
  const ordered = () => {
    const column = columns.find((c) => c.key === sortKey);
    if (!column) return rows;
    const sorted = [...rows].sort((a, b) => {
      const x = sortValue(column, a);
      const y = sortValue(column, b);
      if (typeof x === "number" && typeof y === "number") return x - y;
      return String(x).localeCompare(String(y), undefined, { numeric: true, sensitivity: "base" });
    });
    return ascending ? sorted : sorted.reverse();
  };
  const picked = () => rows.filter((row) => selected.has(row));

  const toolbarArea = h("div", { class: "report-toolbar" });
  const tableArea = h("div", {});
  const count = h("span", { class: "muted" });
  const columnsLabel = h("summary", {});
  const download = h("button", { class: "btn small", type: "button" }, "Download for Excel");

  // Nothing chosen: one line on how to choose. Something chosen: who, a way to clear it, and only
  // the actions that apply to it
  const drawToolbar = () => {
    const ticked = picked();
    count.textContent = ticked.length
      ? `${ticked.length} chosen: the download has only those rows`
      : `${rows.length} row${rows.length === 1 ? "" : "s"}`;
    if (!toolbar) return;
    if (!ticked.length) {
      toolbarArea.className = "report-toolbar empty";
      toolbarArea.replaceChildren(h("span", {}, "Click a row (or its box) to choose it, then pick an action here. The box in the heading chooses every row."));
      return;
    }
    const names = ticked.slice(0, 3).map(rowLabel).join(", ") + (ticked.length > 3 ? ` and ${ticked.length - 3} more` : "");
    const clear = h("button", { class: "btn ghost small", type: "button" }, "Clear");
    clear.addEventListener("click", () => {
      selected.clear();
      draw();
    });
    const actions = toolbar(ticked).filter(Boolean);
    toolbarArea.className = "report-toolbar";
    toolbarArea.replaceChildren(
      h("div", { class: "row toolbar-who" }, h("b", {}, `Chosen: ${names}`), clear),
      actions.length ? h("div", { class: "row toolbar-actions" }, actions) : h("span", { class: "muted" }, "Nothing can be done to all of these at once. Choose fewer."),
    );
  };

  const draw = () => {
    const shown = columns.filter((c) => chosen.has(c.key));
    const list = ordered();
    const all = toolbar && h("input", { type: "checkbox", "aria-label": "Select all", checked: selected.size === rows.length });
    all?.addEventListener("change", () => {
      if (all.checked) rows.forEach((row) => selected.add(row));
      else selected.clear();
      draw();
    });
    const heading = (c) => {
      const mark = c.key === sortKey ? (ascending ? " ▲" : " ▼") : "";
      const th = h("th", { class: "sortable", title: "Sort" }, c.label + mark);
      th.addEventListener("click", () => {
        ascending = c.key === sortKey ? !ascending : true;
        sortKey = c.key;
        draw();
      });
      return th;
    };
    const toggle = (row) => {
      if (selected.has(row)) selected.delete(row);
      else selected.add(row);
      draw();
    };
    const line = (row) => {
      const box = toolbar && h("input", { type: "checkbox", "aria-label": "Choose row", checked: selected.has(row) });
      box?.addEventListener("change", () => toggle(row));
      const tr = h("tr", { class: toolbar ? `choosable${selected.has(row) ? " picked" : ""}` : "" }, toolbar && h("td", { class: "tick" }, box), shown.map((c) => h("td", {}, text(c, row))));
      // a click anywhere on the row chooses it, except on the box itself (it has its own handler)
      if (toolbar) tr.addEventListener("click", (event) => event.target !== box && toggle(row));
      return tr;
    };
    tableArea.replaceChildren(h("div", { class: "table-wrap" },
      h("table", {},
        h("thead", {}, h("tr", {}, toolbar && h("th", { class: "tick" }, all), shown.map(heading))),
        h("tbody", {}, list.map(line)),
      ),
    ));
    columnsLabel.textContent = `Columns (${chosen.size} of ${columns.length})`;
    drawToolbar();
  };
  const boxes = columns.map((c) => {
    const box = h("input", { type: "checkbox", checked: chosen.has(c.key) });
    box.addEventListener("change", () => {
      if (box.checked) chosen.add(c.key);
      else chosen.delete(c.key);
      draw();
    });
    return h("label", { class: "report-column" }, box, c.label);
  });
  download.addEventListener("click", () => {
    const shown = columns.filter((c) => chosen.has(c.key));
    const ticked = picked();
    const out = ordered().filter((row) => !ticked.length || selected.has(row));
    const lines = [shown.map((c) => c.label), ...out.map((row) => shown.map((c) => text(c, row)))];
    // the byte order mark makes Excel read the file as UTF-8, so Japanese names show correctly
    saveFile(new Blob(["\u{feff}" + lines.map(csvLine).join("\r\n")], { type: "text/csv;charset=utf-8" }), fileName);
  });
  draw();
  return h("div", { class: "stack" },
    toolbar && toolbarArea,
    tableArea,
    h("div", { class: "row report-foot" },
      download,
      count,
      h("details", { class: "report-columns" },
        columnsLabel,
        h("div", { class: "row" }, boxes),
      ),
    ),
  );
}

// Quoted fields may hold commas, quotes and line breaks (RFC 4180)
export function parseCsv(text) {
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

// A parsed CSV (first line the header) as one object per line
export function csvRecords(text) {
  const [header, ...lines] = parseCsv(text);
  if (!header) return [];
  return lines.filter((line) => line.length === header.length).map((line) => Object.fromEntries(header.map((key, i) => [key, line[i]])));
}

function csvLine(values) {
  return values.map((v) => (/[",\r\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v)).join(",");
}

export function saveFile(blob, name) {
  const link = h("a", { href: URL.createObjectURL(blob), download: name });
  document.body.append(link);
  link.click();
  link.remove();
}

// Dates in the reader's own format; the time only where it matters
export function day(value) {
  return value ? new Date(value).toLocaleDateString() : "";
}

export function dayTime(value) {
  return value ? new Date(value).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "";
}

export function yesNoText(value) {
  return value ? "Yes" : "No";
}

export function capital(value) {
  return value ? String(value).charAt(0).toUpperCase() + String(value).slice(1).replace(/_/g, " ") : "";
}
