import { cover, portrait } from "./media.js";
import { labels } from "./core.js";

function date(value) {
  if (!value) return "";
  const parsed = new Date(value);
  return parsed.toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    ...(parsed.getFullYear() !== new Date().getFullYear() ? { year: "numeric" } : {}),
  });
}

// DOM rendering only; requests and selection remain with the dig controller.
export function createHistoryRenderer({ el, button, icon, link, profile, playTrack }) {
  function setsSection(items) {
    const sets = el("section");
    sets.append(el("h3", "Sets checked"));
    if (items == null) sets.append(el("p", "Set titles weren't saved for this older search.", "muted"));
    else if (!items.length) sets.append(el("p", "No new sets checked.", "muted"));
    else for (const set of items) {
      const row = el("div", null, "dig-set");
      row.append(link(set.title, set.url));
      if (set.recorded_at) row.append(el("small", date(set.recorded_at), "muted"));
      sets.append(row);
    }
    return sets;
  }

  function tracksSection(items) {
    const tracks = el("section");
    tracks.append(el("h3", "Recommended tracks"));
    if (items == null) tracks.append(el("p", "Recommendations weren't recorded for this search.", "muted"));
    else if (!items.length) tracks.append(el("p", "No recommendations from this search.", "muted"));
    else for (const item of items) {
      const row = el("div", null, "dig-track");
      const play = button("", () => playTrack(item, items), "dig-track-play");
      play.setAttribute("aria-label", `Play ${item.title} by ${item.artist}`);
      play.dataset.trackId = item.track_id;
      play.append(cover(item), el("span", "▷", "dig-play-symbol"));
      const title = el("span");
      title.append(el("strong", item.title), el("small", item.artist, "muted"));
      play.append(title);
      row.append(play);
      if (labels[item.verdict]) {
        const feedback = el("span", null, `dig-review ${item.verdict}`);
        feedback.setAttribute("role", "img");
        feedback.setAttribute("aria-label", labels[item.verdict]);
        feedback.title = labels[item.verdict];
        feedback.append(icon(item.verdict));
        row.append(feedback);
      }
      tracks.append(row);
    }
    return tracks;
  }

  return function renderPerson(person, add, selected) {
    const expandable = Boolean(person.sets?.length || person.recommendations?.length);
    const entry = el(expandable ? "details" : "article", null, "dig-history-person");
    const heading = el(expandable ? "summary" : "div", null, "dig-history-heading");
    heading.append(portrait(person));
    const identity = el("span", null, "dig-history-identity");
    identity.append(link(person.name, profile(person), "dig-person-name"));
    const facts = el("span", null, "dig-history-facts muted");
    const setCount = person.set_count ?? person.sets?.length;
    if (setCount != null) {
      const text = setCount ? `${setCount} ${setCount === 1 ? "set" : "sets"} checked` : "No new sets";
      facts.append(el("span", text));
    }
    if (person.recommendations != null && setCount !== 0) {
      const count = person.recommendations.length;
      facts.append(el("span", `${count} ${count === 1 ? "recommendation" : "recommendations"}`));
    }
    if (person.sets == null) facts.append(el("span", "Older search details unavailable"));
    identity.append(facts);
    const dates = el("span", null, "dig-history-dates muted");
    const due = new Date(person.waiting_until) > new Date()
      ? `Back on deck ${date(person.waiting_until)}`
      : "Ready for another search";
    dates.append(
      el("span", `Last searched ${date(person.checked_at)}`),
      el("span", due, "dig-due"),
    );
    identity.append(dates);
    heading.append(identity);
    const pick = button("+ Add", event => {
      event.preventDefault();
      event.stopPropagation();
      add(person);
    }, "text-button dig-history-add");
    pick.setAttribute("aria-label", `Add ${person.name} to this dig`);
    pick.hidden = selected;
    heading.append(pick);
    entry.append(heading);
    if (!expandable) return { entry, pick };
    const content = el("div", null, "dig-history-content");
    content.append(setsSection(person.sets), tracksSection(person.recommendations));
    entry.append(content);
    return { entry, pick };
  };
}
