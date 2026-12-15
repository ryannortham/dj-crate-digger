import { notifyRunnerComplete, waitForRunner } from "@/lib/runner-wait";
import { api, ApiError, json, queryClient } from "@/lib/api";
import { streamRun } from "@/lib/run-stream";
import { replaceEqualDeep, type InfiniteData } from "@tanstack/react-query";
import type {
  Appearance,
  HistoryPerson,
  Link,
  Page,
  Person,
  PersonProfile,
  Queue,
  Run,
  Track,
} from "@/lib/types";
import {
  beginArtwork,
  coverKey,
  portraitKey,
  updateArtworkPending,
  finishArtwork,
} from "@/lib/artwork-pending";
import { artworkUrl } from "@/components/artwork";

interface ArtworkSnapshot {
  items: { track_id: number; links: Link[] }[];
  people: Person[];
  pending?: { tracks: number[]; people: number[] };
}

export function applyArtwork(snapshot: ArtworkSnapshot) {
  queryClient.setQueryData<Record<number, Person>>(
    ["artwork-people"],
    (data) => ({
      ...data,
      ...Object.fromEntries(
        snapshot.people
          .filter((p) => p.person_id !== undefined)
          .map((p): [number, Person] => [p.person_id!, p]),
      ),
    }),
  );
  const links = new Map(
    snapshot.items.map((item) => [item.track_id, item.links]),
  );
  const people = new Map(
    snapshot.people.map((person) => [person.person_id, person.artwork]),
  );
  const person = <T extends Pick<Person, "person_id" | "artwork">>(
    value: T,
  ): T =>
    people.has(value.person_id)
      ? { ...value, artwork: people.get(value.person_id) }
      : value;
  const track = (value: Track): Track => ({
    ...value,
    ...(links.has(value.track_id) ? { links: links.get(value.track_id) } : {}),
    facts: value.facts && {
      ...value.facts,
      ...(links.has(value.track_id)
        ? { links: links.get(value.track_id) }
        : {}),
      dj_people: value.facts.dj_people?.map(person),
      credits: value.facts.credits?.map((credit) => ({
        ...credit,
        ...(people.has(credit.person_id)
          ? { artwork: people.get(credit.person_id) }
          : {}),
      })),
    },
    appearances: value.appearances?.map((appearance) => ({
      ...appearance,
      curator_people: appearance.curator_people?.map(person),
    })),
    related_tracks: value.related_tracks?.map(track),
  });
  // Only image/link fields change: reviews, ordering, pagination and presentation receipts survive.
  queryClient.setQueriesData<Queue>({ queryKey: ["library"] }, (data) =>
    data ? { ...data, items: data.items.map(track) } : data,
  );
  queryClient.setQueriesData<Track>({ queryKey: ["track"] }, (data) =>
    data ? track(data) : data,
  );
  const profile = (value: PersonProfile): PersonProfile => ({
    ...person(value),
    recommendations: value.recommendations
      ? {
          ...value.recommendations,
          items: value.recommendations.items.map(track),
        }
      : value.recommendations,
    collection: {
      ...value.collection,
      items: value.collection.items.map(track),
    },
  });
  queryClient.setQueriesData<
    PersonProfile | InfiniteData<PersonProfile | Page<Track | Appearance>>
  >(
    {
      queryKey: ["people"],
      predicate: (query) => typeof query.queryKey[1] === "number",
    },
    (data) =>
      !data
        ? data
        : "pages" in data
          ? {
              ...data,
              pages: data.pages.map((page) =>
                "items" in page
                  ? {
                      ...page,
                      items: page.items.map((item) =>
                        "track_id" in item ? track(item) : item,
                      ),
                    }
                  : profile(page),
              ),
            }
          : profile(data),
  );
  queryClient.setQueriesData<InfiniteData<Page<HistoryPerson>>>(
    { queryKey: ["search-history"] },
    (data) =>
      data
        ? {
            ...data,
            pages: data.pages.map((page) => ({
              ...page,
              items: page.items.map((value) => ({
                ...person(value),
                recommendations:
                  value.recommendations?.map(track) ?? value.recommendations,
              })),
            })),
          }
        : data,
  );
}

const pause = () => new Promise((resolve) => setTimeout(resolve, 1200));

// Negative request IDs own standalone portraits; positive IDs own track artwork.
const requestIds = (trackIds: number[], personIds: number[]) => [
  ...trackIds,
  ...personIds.map((id) => -id),
];

export async function enrichArtwork(
  trackIds: number[],
  personIds: number[] = [],
) {
  let run: Run;
  let conflicts = 0;
  for (;;) {
    try {
      run = await api<Run>(
        "/api/runs",
        json("POST", {
          kind: "artwork-enrich",
          params: {
            track_ids: trackIds,
            ...(personIds.length ? { person_ids: personIds } : {}),
          },
        }),
      );
      break;
    } catch (error) {
      if (!(error instanceof ApiError) || error.status !== 409) throw error;
      // A dig or another browser owns the runner. Leave the list usable and wait our turn.
      await waitForRunner(conflicts++);
    }
  }
  const query = new URLSearchParams([
    ...trackIds.map((id) => ["track_ids", String(id)]),
    ...personIds.map((id) => ["person_ids", String(id)]),
  ]);
  const ids = requestIds(trackIds, personIds);
  let previous: ArtworkSnapshot | undefined;
  let inFlight: Promise<void> | undefined;
  let dirty = false;
  let lastFetch = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;

  const fetchSnapshot = async () => {
    lastFetch = Date.now();
    const snapshot = await api<ArtworkSnapshot>(`/api/artwork?${query}`);
    const current = replaceEqualDeep(previous, snapshot);
    if (
      !previous ||
      current.items !== previous.items ||
      current.people !== previous.people
    ) {
      applyArtwork(current);
    }
    previous = current;
    if (snapshot.pending) {
      updateArtworkPending(
        ids,
        new Set([
          ...snapshot.pending.tracks.map(coverKey),
          ...snapshot.pending.people.map(portraitKey),
        ]),
        snapshot.people.flatMap((person) =>
          person.person_id === undefined ? [] : [person.person_id],
        ),
      );
    }
  };

  // Coalesce rapid SSE updates into one active snapshot fetch plus at most one trailing read.
  const refresh = (): Promise<void> => {
    if (timer) {
      clearTimeout(timer);
      timer = undefined;
    }
    if (inFlight) {
      dirty = true;
      return inFlight;
    }
    inFlight = (async () => {
      do {
        dirty = false;
        await fetchSnapshot();
      } while (dirty);
    })().finally(() => {
      inFlight = undefined;
    });
    return inFlight;
  };

  const scheduleRefresh = () => {
    const wait = 150 - (Date.now() - lastFetch);
    if (wait <= 0 || inFlight) {
      void refresh().catch(() => {});
      return;
    }
    if (!timer) {
      timer = setTimeout(() => {
        timer = undefined;
        void refresh().catch(() => {});
      }, wait);
    }
  };

  await refresh();
  if (run.status === "running") {
    const controller = new AbortController();
    let lastSequence = run.progress?.sequence ?? 0;
    try {
      run = await streamRun(run, controller.signal, (update) => {
        run = update;
        const sequence = update.progress?.sequence ?? 0;
        if (sequence > lastSequence) {
          lastSequence = sequence;
          scheduleRefresh();
        }
      });
    } catch {
      // Fall back to polling when SSE is unavailable or interrupted mid-run.
      while (run.status === "running") {
        await pause();
        run = await api<Run>(`/api/runs/${run.id}`);
        if (run.status === "running") await refresh();
      }
    } finally {
      controller.abort();
      if (timer) {
        clearTimeout(timer);
        timer = undefined;
      }
    }
    await refresh();
  }
  notifyRunnerComplete();
  await Promise.all(
    personIds.map((id) =>
      queryClient.invalidateQueries({ queryKey: ["people", id] }),
    ),
  );
  return run;
}

const pending = new Set<number>();
const active = new Set<number>();
const checked = new Map<number, number>();
let working: Promise<void> | undefined;

export function requestArtwork(
  tracks: Track[],
  people: Person[] = [],
): Promise<void> {
  const now = Date.now();
  for (const [id, time] of checked)
    if (now - time >= 60_000) checked.delete(id);
  queueTrackArtwork(tracks);
  queuePersonArtwork(people);
  if (!working && pending.size) {
    working = (async () => {
      while (pending.size) {
        const ids = [...pending].slice(0, 50);
        for (const id of ids) {
          pending.delete(id);
          active.add(id);
        }
        try {
          let run: Run;
          do {
            run = await enrichArtwork(
              ids.filter((id) => id > 0),
              ids.filter((id) => id < 0).map((id) => -id),
            );
            // A page can exceed the shared request budget; continue only while making progress.
          } while (
            run.result?.enrichment?.deferred &&
            run.result.enrichment.completed
          );
        } catch {
          // Optional artwork must not interrupt listening; another visit can try again.
        } finally {
          finishArtwork(ids);
          for (const id of ids) {
            active.delete(id);
            checked.set(id, Date.now());
          }
        }
      }
    })().finally(() => {
      working = undefined;
    });
  }
  return working ?? Promise.resolve();
}

function queueTrackArtwork(tracks: Track[]) {
  for (const track of tracks) {
    const people = [
      ...(track.facts?.dj_people ?? []),
      ...(track.facts?.credits ?? []),
    ];
    const missing =
      !(track.links ?? track.facts?.links ?? []).some((link) =>
        artworkUrl(link.artwork_url),
      ) ||
      people.some(
        (person) => !person.artwork?.some((image) => artworkUrl(image.url)),
      );
    if (
      missing &&
      !pending.has(track.track_id) &&
      !active.has(track.track_id) &&
      !checked.has(track.track_id)
    ) {
      pending.add(track.track_id);
      beginArtwork(track.track_id, [
        ...(!(track.links ?? track.facts?.links ?? []).some((link) =>
          artworkUrl(link.artwork_url),
        )
          ? [coverKey(track.track_id)]
          : []),
        ...people
          .filter(
            (person) =>
              person.person_id !== undefined &&
              !person.artwork?.some((image) => artworkUrl(image.url)),
          )
          .map((person) => portraitKey(person.person_id!)),
      ]);
    }
  }
}

function queuePersonArtwork(people: Person[]) {
  for (const person of people) {
    if (
      person.person_id === undefined ||
      (person.artwork?.some((image) => artworkUrl(image.url)) &&
        !person.biography_pending)
    )
      continue;
    const id = -person.person_id;
    if (!pending.has(id) && !active.has(id) && !checked.has(id)) {
      pending.add(id);
      if (!person.artwork?.some((image) => artworkUrl(image.url))) {
        beginArtwork(id, [portraitKey(person.person_id)]);
      }
    }
  }
}
