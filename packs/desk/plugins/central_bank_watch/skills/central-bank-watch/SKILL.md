---
name: central-bank-watch
description: "Checking what the central bank officials the user follows (Fed, BoE, ECB, BoJ) have said lately: speeches, announcements and X posts, recorded to the user's Desk without repeats. Triggers on what did Fed / ECB speakers say, central bank watch, Fedspeak round-up, check my followed officials, a recurring check of them. Unlocks ReadOfficialWatch, RecordOfficialItem."
---

# Central bank watch

The user follows officials, or whole banks, on the Desk's Central banks tab. A run finds what they said since the last run, records it there, and reports it. What the user sees on the Desk is what you record, so a run that finds something and does not record it has not happened for them.

## A run

1. **`ReadOfficialWatch`.** With nobody followed, say how to follow (the Desk's Central banks tab) or ask whom to watch, and stop. With the user's question naming one bank, pass it.
2. **Speeches and announcements.** For each followed official, open the speeches page the tool gives (or the site it says to start at) and take what is newer than the addresses under *Already recorded*; on a first run, the last 14 days. A speech's address is its own page (text, transcript or video), never the listing. When a whole bank is followed, its policy statements and press releases count as `announcement`s under the bank's key.
3. **X posts.** None of these officials has a personal X account linked from their bank's pages, so X means the banks' own accounts the tool lists. Search them with the `x_api` connector (`from:<handle>` since the last recorded post, or 7 days). It needs `X_BEARER_TOKEN` in the vault: when the connector is not available or the token is not there, skip X and say in the reply that X was skipped for want of a token. Do not scrape x.com instead. Record a post only when it carries policy content (a speech link, a statement, remarks), not routine site promotion.
4. **Read before you summarise.** Each item's summary is two or three sentences on what it says about policy, in the official's own terms, with numbers as given. No hawkish or dovish label or score.
5. **`RecordOfficialItem`, once**, with every item found. An address already there is skipped and reported back; a refused field comes back to fix.
6. **Reply** with what is new, newest first under each official, each with its link and whether the official votes this year. End with what was skipped (X without a token, a page that would not load) and anything recorded before. With nothing new, say so in one line.

A recurring check (an automation running this skill) is the same run: report only what it recorded this time.
