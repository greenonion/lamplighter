# The Lamplighter

## Subscribe

`lamplighter.xml` is the published RSS feed. It carries original article URLs, dates and source labels but no excerpts. The publisher is prefixed to each item title so it is visible in Reader’s feed list.

To try it in Reader, paste `https://www.nikosfertakis.com/lamplighter/lamplighter.xml` into **Manage feeds → Add feeds**. GitHub Pages serves the snapshot from the `main` branch. Reader can't subscribe to a local XML file. The snapshot doesn't use Dinnertime or require any change to the Bear Blog or DNS.

## Daily refresh

[Update The Lamplighter](https://github.com/greenonion/lamplighter/actions/workflows/lamplighter.yml) runs once a day at **06:15 Europe/Athens** (local time year-round). To check for updates early, use **Run workflow**. GitHub may delay scheduled starts.

The job applies the rules below and adds only new matching articles, keeping their original dates and leaving existing items and IDs in place. If there are no new matches, it does not commit or redeploy an unchanged feed. A failed Pages deployment can be retried from the saved RSS on the next run. Changes to `main` also deploy the three static site files.

## Preview the next batch locally

From this directory, run `python3.11 preview.py` (Python 3.11 or newer, no dependencies). Add `--details` to see why each entry was rejected, or `--days 14` to widen the default seven-day lookback.

The preview reads the source URLs from `longreads-trial.opml` and excludes links already in `lamplighter.xml`. It proposes every qualifying entry in publication-date order, without a batch or per-source cap. It trusts Aeon Essays, The Guardian Long Read and The Quietus Opinion & Essays; elsewhere it looks for at least 10 minutes or 2,000 words in publisher metadata, or at least 2,000 words in the public article’s paragraphs. Unknown length is allowed for Quanta Magazine and The Books’ Journal’s **Κριτικές** feed, or for entries carrying an exact `Long Read(s)`, `Essay(s)`, or `Feature(s)` RSS category (case-insensitive). These exceptions do not override evidence that a piece is short. Podcast and video entries and Γαστρονόμος’s `Sponsored` items are excluded.

Publisher-specific format rules run before length checks: Outside entries tagged `Travel Guide` (or titled “Guide to” under `/adventure-travel/`) are skipped, as are the observed Smithsonian roundup headline formats and LiFO’s `N βιβλία που μόλις κυκλοφόρησαν` catalogues under `/culture/vivlio/`. These identify observed formats without excluding book criticism or numbered titles generally.

The report breaks down selections by publication and by verified length, dedicated feed, or unknown length. The preview does not publish RSS, retain history between runs, or schedule updates. See the [dry-run plan](docs/plans/2026-12-19-dry-run.md) for scope.

## Individual-feed trial (optional)

Import `longreads-trial.opml` into [Readwise Reader](https://read.readwise.io/feed/sources): drag the file onto the web app, or press `U` and choose it. Then group the imported sources under **Longreads trial** in **Manage feeds**. The OPML is a flat list of subscriptions, not a length filter or a synced configuration. If an article shows only a snippet, try Reader’s [Report partial feed content](https://docs.readwise.io/reader/docs/faqs/feed) command. This does not grant paid access.

## Feed audit

The OPML includes 19 of the 20 publications from `publications.txt`, one feed per publication. Each listed endpoint returned RSS containing articles or posts when sampled. This was an HTTP/XML check, not an import into a Reader account or a paywall check on every story.

| Publication | Trial choice and caveats |
| --- | --- |
| London Review of Books | Issue feed; book reviews and essays alongside some short material, and entries arrive in batches. Subscription limits apply. The feed sends blank lines before its XML declaration; strict parsers can reject it. |
| The New Yorker | [Reporting](https://www.newyorker.com/about/feeds) rather than the whole magazine, which includes puzzles and other short material. This also leaves out some essays and criticism. Subscription limits apply. |
| The Guardian Long Read | Dedicated series feed. Also includes podcast editions; `/news/audio/` identifies those URLs. Returned RSS on two checks, but HTTP 403 with curl. |
| The Quietus | **Opinion & Essays**, rather than the review-heavy main feed. [Interviews](https://thequietus.com/columns/interviews/feed/) is a separate verified feed if wanted later. |
| Aquarium Drunkard | Main feed. Sample included mixes, radio announcements and membership posts alongside writing; some material is members-only. |
| The Public Domain Review | Main feed; mixes essays with collection posts and blog updates. `/essay/` identifies essays if we filter later. |
| Smithsonian | **History**, rather than Latest Articles, whose sample was dominated by Smart News. A narrower starting point, not the whole magazine. |
| Places Journal | Working FeedBurner feed; sampled mostly `/article/` links and an occasional news item. The publisher site returned HTTP 403 to my automated fetches, so confirm article extraction in Reader. |
| Aeon | **Essays** feed; the general RSS contains both essays and videos. |
| The Point | Main feed; sampled criticism and essays. Posts were spaced weeks apart in the sample. |
| Nautilus | Main feed; a fast-moving mix, not specifically long-form. |
| Quanta Magazine | Main feed; mostly science reporting in the sample. The feed carries summaries, not the full article text. |
| Outside | Main feed is a noisy fallback: news, travel advice, workouts and gear in the sample. The [Long Reads page](https://www.outsideonline.com/tag/outside-features/) works, but the corresponding RSS URLs tested returned HTML. A prime candidate to mute if it swamps the trial. |
| Blackbird Spyplane | Public Substack RSS; some posts are paid. Judge access in Reader separately from whether the feed delivers an entry. |
| Vestoj | Active essay feed with full-text content in sampled entries, but low volume. Browse the archive if nothing arrives during the trial. |
| Χάρτης | **Not imported.** No public feed verified: no RSS/Atom autodiscovery on the homepage or contents page, and the common feed URLs tested returned 404. Use the [current issue’s contents](https://www.hartismag.gr/periehomena) manually for now. |
| The Books’ Journal | **Κριτικές** returned reviews rather than issue announcements. The homepage feeds were empty, and the site was intermittent in earlier checks. If you imported the old general section feed, remove it in Reader; OPML does not replace existing subscriptions. |
| Ο Αναγνώστης | **Θέματα** covers criticism and cultural features. [Βιβλία](https://www.oanagnostis.gr/category/vivlia/feed/) is a verified alternative for book coverage. |
| LiFO | **Πολιτισμός** at `/rss/culture`: 16 of 20 sampled entries were under `/culture/`, with a few podcasts and videos. `/culture/rss.xml` was mostly news. |
| Γαστρονόμος | **Τοπικές Κουζίνες** covers food history, regional cuisine and producer profiles, but includes promotions. The aggregator excludes items whose RSS category is `Sponsored` (trim whitespace and match case-insensitively) regardless of length. This matched 3 of 12 sampled entries. Use explicit publisher labels, not brand mentions; flag unlabelled promotions during the trial so we can identify further reliable signals. The OPML trial does not apply the filter. |

## What to notice over a week

- Which sources produced pieces you actually opened or saved?
- Which buried those pieces under short news, podcasts, announcements, or paywalls?
- Which articles arrived as snippets or failed to load? In particular, browse Χάρτης manually so the trial doesn't judge it on feed availability alone.

Keep Dinnertime separate for comparison. Add an aggregator only if you want one subscription or if the trial identifies specific filtering rules worth enforcing.
