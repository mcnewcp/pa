# A captured daily note carries its vault path and capture time in a capture header

A daily note's episode id is its vault path plus a hash of its text, and ADR-0001 requires ids to be derived from the raw payload alone, so renormalize can recompute them from `l0/raw/`. A note file's bytes don't contain its own path, and its L0 file name is the episode id. So the captured raw payload is the note's bytes behind a short header of `Name: value` lines and a blank line. The header has the same shape as an email's headers. The note's day comes from the date in its file name, and the version component hashes only the note's bytes after the header.

The header has two required fields:

- `Vault-Path`: the note's path in the vault, for example `Daily/2026-10-05.md`.
- `Captured-At`: when the collector read this version of the note, as an ISO 8601 time with a UTC offset, for example `2026-10-06T01:00:00-05:00`. It is the envelope's `captured_at`.

```
Vault-Path: Daily/2026-10-05.md
Captured-At: 2026-10-06T01:00:00-05:00

## Swim lessons
...
```

## Why `Captured-At` is in the header (amended for #53)

A note corrected after capture is a second version: the same vault path, a new episode id. Episode selection reads only the latest version of each vault path, so the versions need an order, and nothing else in L0 gives one. Every version has the same `occurred_at`, the day. The `captured_at` that ingest gives is when the payload landed in L0, and ingest takes the inbox in file-name order, which can put a same-day correction before the note it corrects; an eval harness ingests the whole corpus at one time. Only the collector knows when it read each version, so it writes that down in the payload, where renormalize can read it again.

## Why the day is in the owner's time zone (amended for #157)

The owner writes a note on their own calendar day, and neither the note nor the vault records a time zone. A note's `occurred_at` was first its day from midnight to midnight UTC. West of UTC that span starts the evening before: a note named `2026-10-05` started at 19:00 on October 4 in Chicago. Anything that read an episode's time in the owner's zone put the note a day early, and the span covered the wrong 24 hours.

So the span runs from midnight to midnight in the owner's time zone, which the normalizer is given from instance configuration (`PA_TIME_ZONE`), as it is given the owner. The span is 23 or 25 hours on a day the clocks change. The episode id doesn't depend on the zone.

Options considered for where the zone comes from:

- **A `Time-Zone` field in the capture header.** Rejected: the notes already in L0 and the frozen corpus have none, so the configured zone would still be needed for them, and one fact would have two sources.
- **The UTC offset of `Captured-At`.** Rejected: it is the offset when the collector read the note, which differs from the offset on the note's day across a clock change, and nothing obliges a writer to give the time in the owner's zone.
- **Keep the UTC span and correct for it wherever a time is read.** Rejected: batches already carried such a rule for the day log, and every other reader (the assistant reading an envelope, a time range in the catalog, the judge) would need it too.

## A check-off's capture header (amended for #198)

A check-off, the owner's mark on an item of the action items page (#183), is captured behind the same header, with `Captured-At` alone: its payload already names its item. Its versions are ordered by `Captured-At` as a note's are, and it differs from a note in two ways:

- **It occurred at `Captured-At`.** A mark has no day of its own, and nothing records when the owner made it. The collector reads the page every capture cycle and writes a payload only when an item's mark changes, so `Captured-At` is when it first read that version.
- **`Captured-At` is part of its episode id.** A mark made, undone and made again is three versions. With versions told apart by content alone, as a note's are, the third would be the first again: ingest would find it unchanged, and the undone mark would stay the latest. So the same mark read at another time is another episode, which says the same thing and supersedes the earlier one.

## Considered Options

- **Inject the path into the note's YAML frontmatter.** Rejected: it rewrites the owner's own properties block, and a note that already has frontmatter would need merging rather than prefixing.
- **Carry the path in the inbox file name or the L0 path.** Rejected: the inbox name is lost once the payload lands, and the raw file in L0 is named by episode id, so renormalize could no longer recompute the id.
- **Order versions by the `captured_at` ingest gives, ties broken by episode id.** Rejected: in an eval build every episode has the same `captured_at`, so the order is effectively random.
- **Read `Captured-At` from the raw payload at selection, outside this contract.** Rejected: the ordering would rest on a header no collector is obliged to write.

## Consequences

- The corpus generator and the future Obsidian collector must write both fields. A note without either is malformed and goes to quarantine. Other header fields are ignored, so either writer can add fields later without breaking older payloads.
- `Captured-At` is a volatile field like every `captured_at`: it is not in the version hash or the `content_hash`, so a re-capture of an unchanged note is the same episode with the same content.
- Versions of a note are ordered by `captured_at`, then episode id. Episode selection (`pa_core.selection`) keeps the latest version of each vault path only.
- A note's `occurred_at` is the day it is named for in the owner's time zone, from one midnight to the next (see above).
- The owner and the owner's time zone, from instance configuration, give the note its author and its day, so a note's envelope and `content_hash` depend on that configuration as well as the raw payload. Changing the owner's name, first email address, or time zone makes a re-capture of an already ingested note go to quarantine. Run renormalize after changing it.
- A data root ingested before #157 has notes whose `occurred_at` is a UTC day. Run `pa renormalize` once to give every note the owner's day. Raw payloads stay where they are. Until then a re-capture of such a note goes to quarantine, since its envelope differs. Day logs are unaffected: a batch puts an episode that spans whole days from a midnight on its own date, whatever the time zone.
- A cut made before that renormalize keeps the envelopes it was cut with, so its notes keep their UTC days, and so does an eval set written over it. A cut made afterwards has the owner's days.
- Episodes are filed by the UTC month of `occurred_at` (ADR-0001). East of UTC a day starts the day before in UTC, so the note for the first of a month is filed under the month before.
- A data root ingested before `Captured-At` was required has notes whose `captured_at` is when ingest landed them. Run `pa renormalize` once to take every note's `captured_at` from its header; until then, selection orders those versions by the old values.
