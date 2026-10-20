export const labels = { up: "Liked", down: "Disliked", dismiss: "Skipped" };
export function safeUrl(value) {
  try {
    const url = new URL(value);
    return url.protocol === "https:" ? url.href : null;
  } catch {
    return null;
  }
}
export function dateLabel(value) {
  if (!value) return "Date unknown";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "Date unknown"
    : date.toLocaleDateString("en-GB", {
        day: "numeric",
        month: "short",
        year: "numeric",
      });
}
export function queueNotice(notes, ask, spend, assessment) {
  if (assessment?.withheld && assessment.ready === 0) {
    const count = assessment.withheld;
    const pending = `${count} ${count === 1 ? "track is" : "tracks are"} hidden because ${count === 1 ? "its assessment is" : "their assessments are"} missing or incomplete for your current taste settings.`;
    const action = assessment.judge_enabled
      ? "The cause is not available in this status."
      : "Taste assessments are switched off.";
    return `${pending} ${action} ${assessment.ready ? "You can keep listening to the available recommendations." : "No assessed recommendations are available yet."}`;
  }
  // Background assessment problems do not interrupt an otherwise usable queue.
  if (!ask) return "";
  const problems = (notes || []).filter(
    (note) => !/^intent scored \d+ tracks; no crate saved$/.test(note),
  );
  if (!problems.length && !spend?.errors && !spend?.unavailable) return "";
  if (ask && problems.some((note) => note.startsWith("intent ignored:"))) {
    return "Your ask could not be applied. Showing the normal queue. Check Connections in Settings.";
  }
  return ask
    ? "Your ask could not be applied to every track. Some results may not reflect it. Try again or check Sync status."
    : "Some recommendations could not be refreshed. You can still review the available tracks. Check Connections in Settings.";
}
// A review can be saved before the API reports a training error. Always reconcile it.
export async function saveReview(api, id, verdict) {
  try {
    await api(`/api/tracks/${id}/review`, {
      method: "POST",
      body: JSON.stringify({
        verdict,
      }),
    });
    return { verdict: verdict === "clear" ? null : verdict, saved: true };
  } catch (error) {
    try {
      const track = await api(`/api/tracks/${id}`);
      const actual = track.review ?? null;
      return {
        verdict: actual,
        saved: actual === (verdict === "clear" ? null : verdict),
        reconciled: true,
      };
    } catch {
      return { unknown: true, error };
    }
  }
}
