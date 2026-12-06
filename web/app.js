const byId = (id) => document.getElementById(id);
const labels = {
  closed: "Closed",
  reserved: "Time conflict",
  unverified: "Evidence missing",
  out_of_spec: "Outside limit",
  ready: "Verified & free",
};
const caseList = byId("case-list");
const notice = byId("notice");
const artworkInput = byId("artwork");
const timeInput = byId("install-time");
const form = byId("assessment-form");
const comparison = document.querySelector(".comparison");
const workbench = document.querySelector(".workbench");
const refitButton = byId("record-refit");
let assessment;
let selectedCase;
let pending;
let writing = false;
let currentRefit;
const openingButton = byId("check-opening");

function element(tag, content, className) {
  const item = document.createElement(tag);
  item.textContent = content;
  if (className) item.className = className;
  return item;
}

function clock(minutes) {
  const hours = String(Math.floor(minutes / 60)).padStart(2, "0");
  return hours + ":" + String(minutes % 60).padStart(2, "0");
}

function windowLabel(data) {
  return clock(data.start) + "–" + clock(data.end);
}

function announce(message, error = false) {
  notice.textContent = message;
  notice.classList.toggle("error", error);
}

function showResult(type, caseId) {
  const candidate = assessment.cases.find((item) => item.id === caseId);
  const inventory = type === "inventory";
  let detail;
  if (candidate) {
    detail = candidate.distance + " m away";
    if (inventory) detail += " · closest open, unreserved tabletop case";
    if (candidate.kind === "mount") {
      const mount = candidate.mount_id ?? "No mount recorded";
      const approval = candidate.evidence ?? "approval missing";
      detail += " · " + mount + " · " + approval;
    } else if (!inventory) {
      detail += " · " + reading(candidate) + " · loan condition verified";
    }
  } else {
    detail = inventory
      ? "Every matching case is closed or reserved."
      : "No case meets the recorded loan condition and installation window.";
  }
  byId(type + "-pick").textContent = candidate ? candidate.id + " · " + candidate.name : "No case available";
  byId(type + "-detail").textContent = detail;
}

const svgNamespace = "http://www.w3.org/2000/svg";

function svg(tag, attributes, content) {
  const item = document.createElementNS(svgNamespace, tag);
  for (const [name, value] of Object.entries(attributes)) item.setAttribute(name, value);
  if (content !== undefined) item.textContent = content;
  return item;
}

function graphNode(x, y, width, label, title, style = "", height = 43) {
  const textTop = y + (height - 43) / 2;
  const item = svg("g", { class: "node " + style });
  item.append(
    svg("rect", { x, y, width, height, rx: 5 }),
    svg("text", { x: x + 10, y: textTop + 15, class: "graph-label" }, label),
    svg("text", { x: x + 10, y: textTop + 33, class: "graph-title" }, title),
  );
  return item;
}

function graphLink(x1, x2, y, label, style = "", evidence = "") {
  const item = svg("g", {});
  const emphasis = style === "missing" || style === "failure" ? "failure" : style;
  item.append(
    svg("path", { d: "M" + x1 + " " + y + " H" + x2, class: "link " + style }),
    svg("path", {
      d: "M" + (x2 - 5) + " " + (y - 4) + " l5 4 -5 4",
      class: "link " + emphasis,
    }),
    svg("text", {
      x: (x1 + x2) / 2, y: y - 7, class: "link-label " + emphasis,
    }, label),
  );
  if (evidence) {
    item.append(svg("text", { x: (x1 + x2) / 2, y: y + 15, class: "link-label" }, evidence));
  }
  return item;
}

function reading(candidate) {
  if (candidate.observed === null) return "Missing reading";
  return candidate.kind === "light" ? candidate.observed + " lux" : "Grade " + candidate.observed;
}

function graphFor(candidate) {
  const mountCheck = candidate.kind === "mount";
  const recordExists = Boolean(mountCheck ? candidate.mount_id : candidate.evidence);
  const recordTitle = mountCheck ? candidate.mount_id ?? "Missing mount" : reading(candidate);
  const requirementTitle = candidate.kind === "security" ? "Security grade ≥" + candidate.threshold : candidate.requirement;
  const relationship = mountCheck ? "FITTED_WITH" : "HAS_CHECK";
  let outcome = "verified for";
  if (!candidate.evidence) outcome = mountCheck ? "approval missing" : "reading missing";
  else if (!mountCheck) outcome = candidate.meets_requirement ? "within limit" : "outside limit";
  const name = candidate.artwork + " is on loan under " + candidate.loan + " and requires "
    + candidate.requirement + ". " + candidate.id + " · " + recordTitle + " · " + outcome + ".";
  const diagram = svg("svg", { viewBox: "0 0 700 129", role: "img", "aria-label": name });
  diagram.append(
    graphLink(151, 247, 34, "ON_LOAN_UNDER"),
    graphLink(385, 507, 34, "REQUIRES"),
    graphLink(151, 247, 95, recordExists ? relationship : "record missing", recordExists ? "" : "missing"),
    graphLink(385, 507, 95, outcome, candidate.evidence
      ? (candidate.meets_requirement ? "" : "failure") : "missing"),
    graphNode(12, 12, 139, "Artwork", candidate.artwork),
    graphNode(247, 12, 138, "Loan", candidate.loan),
    graphNode(12, 73, 139, "Display case", candidate.id),
    graphNode(247, 73, 138, mountCheck ? "Mounted cradle" : "Case survey", recordTitle, recordExists ? "" : "missing"),
    graphNode(507, 12, 180, "Loan requirement", requirementTitle, "requirement", 104),
  );
  return diagram;
}

function discoveryGraph(candidate, refit) {
  const name = refit.source + " is closed and fitted with " + refit.mount + ". "
    + refit.mount + " is verified for " + candidate.requirement + " under " + refit.approval + ". "
    + refit.destination + " accepts " + refit.mount + " under " + refit.compatibility + ". Proposed refit.";
  const diagram = svg("svg", { viewBox: "0 0 700 107", role: "img", "aria-label": name });
  diagram.append(
    graphLink(151, 263, 29, "FITTED_WITH"),
    graphLink(151, 263, 79, "ACCEPTS_MOUNT", "proposed", refit.compatibility),
    graphLink(382, 507, 54, "VERIFIED_FOR", "", refit.approval),
    graphNode(12, 7, 139, "Closed source case", refit.source),
    graphNode(12, 57, 139, "Proposed destination", refit.destination),
    graphNode(263, 7, 119, "Approved cradle", refit.mount, "", 93),
    graphNode(507, 7, 180, "Loan requirement", candidate.requirement, "requirement", 93),
  );
  return diagram;
}

function documentCard(title, body) {
  const card = element("article", "", "document");
  card.append(element("h3", title), element("p", body));
  return card;
}

function bookingLabel(booking) {
  return booking.name + " · " + clock(booking.begins) + "–" + clock(booking.ends);
}

function evidenceText(candidate) {
  if (candidate.kind === "mount") {
    if (candidate.finding) return candidate.finding;
    if (!candidate.mount_id) return "No installed mount is recorded.";
    return candidate.mount_id + " · " + candidate.mount + " has no approval for " + candidate.requirement + ".";
  }
  if (!candidate.evidence) return "No survey is recorded for this condition.";
  return reading(candidate) + " recorded. Required: " + candidate.requirement + ".";
}

function showCase(candidate, option) {
  selectedCase = candidate.id;
  for (const button of caseList.querySelectorAll("button")) {
    button.setAttribute("aria-pressed", String(button.dataset.case === candidate.id));
  }
  byId("proof-case").textContent = candidate.id + " · " + candidate.name + " · " + candidate.distance + " m";
  const status = byId("case-status");
  status.className = "status " + candidate.status;
  status.textContent = labels[candidate.status];
  const options = assessment.refit_candidates;
  const selectedOption = option ?? options.find((move) => move.destination === candidate.id);
  currentRefit = selectedOption?.available ? selectedOption : undefined;
  const blockedRefit = selectedOption && !selectedOption.available;
  const graph = byId("graph");
  graph.replaceChildren();
  if (!blockedRefit) graph.append(graphFor(candidate));
  if (selectedOption) {
    graph.append(element("h3", "Refit discovery path", "discovery-heading"), discoveryGraph(candidate, selectedOption));
  }
  const documents = [documentCard(candidate.source, candidate.clause)];
  if (!blockedRefit) {
    documents.push(documentCard(candidate.evidence ?? "Evidence missing", evidenceText(candidate)));
  }
  if (candidate.closed) documents.push(documentCard("Case closure", "This case is closed for installation."));
  for (const booking of candidate.bookings) {
    if (blockedRefit) graph.append(documentCard("Refit blocked by reservation", bookingLabel(booking)));
    else documents.push(documentCard("Overlapping reservation", bookingLabel(booking)));
  }
  byId("sources").replaceChildren(...documents);

  const optionsPanel = byId("refit-options");
  optionsPanel.hidden = !selectedOption;
  if (!optionsPanel.hidden) {
    byId("refit-list").replaceChildren(...options.map((move) => {
      const destination = assessment.cases.find((item) => item.id === move.destination);
      const booking = destination.bookings[0];
      let reason = "Available · farther from staging";
      if (booking) reason = "Reserved · " + bookingLabel(booking);
      else if (move === options[0]) reason = "Closest available move";
      const item = element("li", "", booking ? "reserved" : "");
      const button = element("button", "", "refit-option");
      button.type = "button";
      button.setAttribute("aria-pressed", String(move === selectedOption));
      button.append(element("strong", move.mount + " → " + move.destination + " · " + move.distance + " m"),
        element("span", reason));
      button.addEventListener("click", () => {
        showCase(destination, move);
        if (move.available && !refitButton.disabled) refitButton.focus();
        else byId("refit-list").querySelector('[aria-pressed="true"]').focus();
      });
      item.append(button);
      return item;
    }));
  }
  byId("refit").hidden = !currentRefit;
  if (currentRefit) {
    byId("refit-title").textContent = "Compatible refit · " + currentRefit.mount + " from " + currentRefit.source;
    byId("refit-detail").textContent = currentRefit.finding;
    byId("refit-confirm").textContent = candidate.mount_id
      ? "Record after moving the mount and removing " + candidate.mount_id + "."
      : "Record after moving the mount.";
    refitButton.textContent = "Record " + currentRefit.mount + " → " + candidate.id;
  }

  const receipt = assessment.receipt;
  byId("receipt").hidden = !receipt;
  if (receipt) {
    byId("receipt-title").textContent = "Saved in Relate · " + receipt.mount + " moved "
      + receipt.source + " → " + receipt.destination;
    byId("receipt-detail").textContent = "Refit " + receipt.id + " · recorded for " + clock(receipt.install_start)
      + (receipt.removed ? " · " + receipt.removed + " removed from " + receipt.destination : "");
  }
}

function inventoryReason(candidate) {
  if (!candidate) return "no open case";
  if (candidate.status === "ready") return candidate.id + " verified";
  if (candidate.kind === "mount") {
    return candidate.mount_id ? candidate.mount_id + " approval missing" : "no mount recorded";
  }
  if (candidate.observed === null) return "survey missing";
  return candidate.kind === "light"
    ? candidate.observed + " lux > " + candidate.threshold + " lux"
    : "grade " + candidate.observed + " < " + candidate.threshold;
}

function showLoanSummary() {
  const loans = assessment.loan_summary;
  const picks = new Set(loans.map(({ inventory }) => inventory?.id));
  const rejected = loans.filter(({ inventory }) => inventory && inventory.status !== "ready").length;
  const sharedPick = picks.size === 1 ? loans[0].inventory?.id : null;
  const lead = sharedPick
    ? "Inventory picks " + sharedPick + " for all " + loans.length + " loans. Relate rules it out for " + rejected + "/" + loans.length + "."
    : "Relate rules out " + rejected + "/" + loans.length + " inventory picks.";
  const reasons = loans.map(({ artwork, inventory }) => artwork + " " + inventoryReason(inventory));
  const summary = byId("loan-summary");
  summary.replaceChildren(element("strong", "At " + clock(assessment.start) + " · " + lead),
    document.createTextNode(" " + reasons.join(" · ")));
  summary.hidden = false;
}

function showRefitComparison() {
  const summary = byId("refit-comparison");
  const receipt = assessment.receipt;
  const current = assessment.cases.find((item) => item.id === assessment.relate_pick);
  const matchesWindow = receipt && receipt.install_start === assessment.start;
  summary.hidden = !matchesWindow || !current || receipt.destination !== current.id;
  if (summary.hidden) return;

  const before = receipt.previous_pick
    ? receipt.previous_pick + " · " + receipt.previous_distance + " m → " : "";
  const displaced = receipt.removed ? " · " + receipt.removed + " lacked approval in " + receipt.destination : "";
  summary.textContent = "Same " + clock(assessment.start) + " · " + before + current.id + " · "
    + current.distance + " m after refit" + displaced;
}

function showNextAction() {
  const opening = assessment.next_opening;
  let message = "Review the missing evidence with the lender before scheduling this installation.";
  if (assessment.relate_pick) {
    message = "Share the " + assessment.relate_pick + " installation brief with the install team.";
  } else if (opening) {
    message = "Earliest eligible case is " + opening.case + " at " + clock(opening.start) + ".";
    openingButton.textContent = "Check " + clock(opening.start);
  }
  byId("next-action-text").textContent = message;
  openingButton.hidden = !opening;
  byId("next-action").hidden = false;
}

function showAssessment() {
  const firstCase = assessment.cases[0];
  if (artworkInput.options.length !== assessment.artworks.length) {
    artworkInput.replaceChildren(...assessment.artworks.map((item) => new Option(item.name, item.id)));
  }
  artworkInput.value = assessment.artwork_id;
  timeInput.value = clock(assessment.start);
  byId("dataset").textContent = "Fictional demo data · " + assessment.artworks.length
    + " artworks · " + assessment.cases.length + " display cases";
  byId("work-title").textContent = assessment.artwork;
  byId("context").textContent = firstCase.context;
  byId("case-count").textContent = assessment.cases.filter((item) => item.status === "ready").length
    + " verified / " + assessment.cases.length;
  showResult("inventory", assessment.inventory_pick);
  showResult("relate", assessment.relate_pick);
  showLoanSummary();
  showRefitComparison();
  showNextAction();
  byId("open-brief").hidden = !assessment.relate_pick;
  for (const button of form.querySelectorAll("[data-time]")) {
    button.setAttribute("aria-pressed", String(button.dataset.time === timeInput.value));
  }
  caseList.replaceChildren();
  for (const candidate of assessment.cases) {
    const button = element("button", "", "case-button");
    const name = element("span", "");
    name.append(element("strong", candidate.id), candidate.name);
    button.type = "button";
    button.dataset.case = candidate.id;
    button.append(name, element("span", labels[candidate.status], "status " + candidate.status));
    button.addEventListener("click", () => showCase(candidate));
    caseList.append(button);
  }
  const initial = assessment.cases.find((item) => item.id === (selectedCase ?? assessment.inventory_pick))
    ?? firstCase;
  showCase(initial);
  byId("cypher").textContent = assessment.queries.map(({ label, cypher, parameters }) =>
    label + "\n" + cypher + "\nParameters " + JSON.stringify(parameters)).join("\n\n");
  byId("store").textContent = assessment.store + " · Relate " + assessment.version;
  comparison.hidden = false;
  workbench.hidden = false;
}

function setBusy(busy) {
  comparison.setAttribute("aria-busy", String(busy));
  workbench.setAttribute("aria-busy", String(busy));
  refitButton.disabled = busy;
  openingButton.disabled = busy;
  byId("open-brief").disabled = busy;
  for (const control of form.elements) {
    control.disabled = writing || (control === artworkInput && !assessment);
  }
}

async function loadAssessment(at, artwork) {
  if (writing) return;
  pending?.abort();
  const request = new AbortController();
  pending = request;
  announce("Checking the Relate store…");
  setBusy(true);
  try {
    const query = new URLSearchParams({ at, artwork });
    const response = await fetch("/api/assessment?" + query, { signal: request.signal });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error ?? "Could not run the assessment.");
    if (pending !== request) return;
    if (data.artwork_id !== assessment?.artwork_id) selectedCase = null;
    assessment = data;
    showAssessment();
    announce("Installation window " + windowLabel(data));
  } catch (error) {
    if (request.signal.aborted) return;
    if (assessment) {
      artworkInput.value = assessment.artwork_id;
      timeInput.value = clock(assessment.start);
    }
    announce(error.message || "Could not run the assessment.", true);
  } finally {
    if (pending === request) {
      pending = null;
      setBusy(false);
    }
  }
}

refitButton.addEventListener("click", async () => {
  if (writing || pending || !currentRefit) return;
  const { source, destination, mount } = currentRefit;
  writing = true;
  setBusy(true);
  announce("Recording " + mount + " in Relate…");
  try {
    const response = await fetch("/api/refit", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ artwork: assessment.artwork_id, at: clock(assessment.start), source, destination, mount }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error ?? "Could not confirm the refit.");
    assessment = data;
    selectedCase = destination;
    showAssessment();
    announce("Saved and re-queried · Installation " + windowLabel(data)
      + " · Relate recommends " + (data.relate_pick ?? "no case") + ".");
    byId("receipt").setAttribute("tabindex", "-1");
    byId("receipt").focus({ preventScroll: true });
  } catch (error) {
    await refreshAfterRefitError(error.message || "Could not confirm the refit.");
  } finally {
    writing = false;
    setBusy(false);
  }
});

async function refreshAfterRefitError(message) {
  writing = false;
  await loadAssessment(clock(assessment.start), assessment.artwork_id);
  announce(message, true);
}

byId("open-brief").addEventListener("click", async () => {
  const dialog = byId("brief-dialog");
  const content = byId("brief-content");
  const download = byId("brief-download");
  const query = new URLSearchParams({ artwork: assessment.artwork_id, at: clock(assessment.start) });
  const url = "/api/brief?" + query;
  content.textContent = "Preparing the installation brief…";
  download.hidden = true;
  dialog.showModal();
  try {
    const response = await fetch(url);
    if (!response.ok) throw new Error((await response.json()).error);
    content.textContent = await response.text();
    download.href = url;
    download.hidden = false;
  } catch (error) {
    content.textContent = error.message || "Could not open the installation brief.";
  }
});

openingButton.addEventListener("click", () => {
  loadAssessment(clock(assessment.next_opening.start), assessment.artwork_id);
});
form.addEventListener("submit", (event) => {
  event.preventDefault();
  loadAssessment(timeInput.value, artworkInput.value);
});
artworkInput.addEventListener("change", () => {
  if (!timeInput.checkValidity()) timeInput.value = clock(assessment.start);
  loadAssessment(timeInput.value, artworkInput.value);
});
for (const button of form.querySelectorAll("[data-time]")) {
  button.addEventListener("click", () => {
    timeInput.value = button.dataset.time;
    loadAssessment(timeInput.value, artworkInput.value);
  });
}
loadAssessment(timeInput.value, artworkInput.value);
