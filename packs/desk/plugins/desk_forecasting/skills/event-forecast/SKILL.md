---
name: event-forecast
description: "Forecasting a recurring event with memory of the last ones: a data release (CPI, payrolls, inventories), an earnings print, a rate decision. Rechecks the reasoning kept from earlier events against today's evidence, records a probability forecast, and after the outcome scores it and keeps what it taught. Triggers on what will X print, odds of a beat or a hike, event preview with probabilities, a trade plan built around a scheduled release, post-release review. Unlocks RecallEventMemory, RecordForecast, RecordOutcome."
---

# Event forecast

A recurring event (the same release and metric, a new period) is forecast better from the structure of the last one than from scratch, on one condition: every remembered link is checked against today's evidence. A map reused unchecked scores no better than no memory, and the gain is largest exactly where a link has since broken or reversed. A past outcome or probability carried forward anchors the next call, so the memory holds neither and you put neither into it.

One series is one event and one metric: "US CPI m/m" and "US core CPI y/y" are two series. Spell a series the way recall returns it, since memory matches the name exactly.

## Before the event

The order matters: evidence is gathered before any probability is considered, and links are judged before direction.

1. **Recall.** `RecallEventMemory` with the series. If it lists a forecast whose outcome is already published, do *After the event* for it first.
2. **Gather current evidence**, all of it dated before now, each fact with its date and source:
   - the target's own recent prints and the consensus or guidance for this one;
   - for every recalled factor, what its `Watch` line says to look up;
   - drivers no map has. A map is an incomplete scaffold; a new factor is found by looking, not by rereading the map.
3. **Give every recalled link a status** from that evidence, never from the map itself:

   | Status | When |
   |---|---|
   | `preserved` | its condition holds now and current evidence shows the same relation |
   | `reversed` | the cause now pushes the effect the other way |
   | `contradicted` | current evidence shows the relation absent, or its `Fails when` has happened |
   | `unverified` | no current evidence either way |

   Current evidence overrides a map. `unverified` is uncertain, not false, and carries little weight. A `contradicted` link is never counted as support, in either direction.
4. **Judge direction, then size, as two questions.** Direction comes from the preserved and reversed links and the new factors. Size needs evidence of magnitude: a measure of the target itself (`direct`) or components that add up to it (`derived`). Evidence that gives the sign and no size is `direction_only`, and `RecordForecast` then refuses a confident top option.
5. **Set the options before the probabilities**: exclusive ranges that cover every case, cut at the thresholds that matter to the trade (consensus, the last print, the level that changes the policy path). Then assign probabilities once. Do not revise them to look better against a number seen afterwards.
6. **`RecordForecast`**, with one `link_checks` entry per recalled link. If `schedule_wakeup` is bound, set one for after the release to resolve it.
7. **In the reply**, show the options with their probabilities, the links by status with the evidence behind each, and what would change the call before the release. A trade plan built on it sizes off these odds: a setup that pays only in a 25% outcome is a small position or none.

## After the event

1. Get the published figure, and read two or three reports that explain why it came out as it did.
2. Build the event's map from those reports: the three to eight factors that drove this outcome, and the links between them. Carry over a prior link that held, leave out one the event showed absent, add what was new. Each link gets its mechanism, the condition it depended on (`holds_when`), what would break or reverse it (`fails_when`) and its source.
3. Keep the outcome out of the map: no published figure, no "beat" or "miss", no probability. `lesson` is one sentence on how to reason next time; `reopen` is the question the next forecast must answer first.
4. **`RecordOutcome`** with the forecast's id and the label of the option that happened. Tell the user the score as returned, a miss as plainly as a hit.

## Starting a series

A series with no memory forecasts from current evidence alone, and says so. When the user wants the fuller version, first build maps for the last two events from reports that explained each one (`RecordOutcome` without `forecast_id`), then forecast against them.
