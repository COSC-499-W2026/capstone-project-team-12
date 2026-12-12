// Report tables: plain column names, a choice of columns and a download that Excel opens with the
// right characters. Used for every report a teacher or an admin can take away.
import { h } from "./ui.js";

// columns: [{ key, label, hidden, value(row) }], hidden ones start unticked; value turns a row into
// the text shown and downloaded (default row[key]). actions(row), if given, adds buttons on screen
// only, never in the file.
export function reportView({ columns, rows, fileName, empty = "Nothing to show", actions }) {
  if (!rows.length) return h("p", { class: "muted" }, empty);
  const chosen = new Set(columns.filter((c) => !c.hidden).map((c) => c.key));
  const text = (column, row) => {
    const value = column.value ? column.value(row) : row[column.key];
    return value === null || value === undefined || value === "" ? "—" : String(value);
  };
  const tableArea = h("div", {});
  const draw = () => {
    const shown = columns.filter((c) => chosen.has(c.key));
    tableArea.replaceChildren(h("div", { class: "table-wrap" },
      h("table", {},
        h("thead", {}, h("tr", {}, shown.map((c) => h("th", {}, c.label)), actions && h("th", {}))),
        h("tbody", {}, rows.map((row) =>
          h("tr", {}, shown.map((c) => h("td", {}, text(c, row))), actions && h("td", {}, h("div", { class: "row nowrap" }, actions(row)))),
        )),
      ),
    ));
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
  const download = h("button", { class: "btn small", type: "button" }, "Download for Excel");
  download.addEventListener("click", () => {
    const shown = columns.filter((c) => chosen.has(c.key));
    const lines = [shown.map((c) => c.label), ...rows.map((row) => shown.map((c) => text(c, row)))];
    // the byte order mark makes Excel read the file as UTF-8, so Japanese names show correctly
    saveFile(new Blob(["\u{feff}" + lines.map(csvLine).join("\r\n")], { type: "text/csv;charset=utf-8" }), fileName);
  });
  draw();
  return h("div", { class: "stack" },
    h("details", { class: "report-columns" },
      h("summary", {}, `Columns (${columns.length})`),
      h("div", { class: "row" }, boxes),
    ),
    tableArea,
    h("div", { class: "row" }, download, h("span", { class: "muted" }, `${rows.length} row${rows.length === 1 ? "" : "s"}, the ticked columns`)),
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
