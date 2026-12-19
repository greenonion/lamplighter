import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from xml.sax.saxutils import escape

from preview import Article, LengthEvidence, Source, canonical_key, measure_page, parse_feed, plan_batch


NOW = datetime(2026, 12, 19, 12, tzinfo=timezone.utc)
MIXED = Source('Mixed', 'https://mixed.example/feed')
ESSAYS = Source('Essays', 'https://essays.example/feed', trusted=True)
GASTRO = Source('Γαστρονόμος', 'https://gastro.example/feed', trusted=True)


def article(path, source=ESSAYS, *, age=1, categories=(), media=False):
    return Article(source, path, f'https://example.org/{path}', NOW - timedelta(hours=age), categories, media)


class FeedTest(unittest.TestCase):
    def test_reads_greek_titles_tags_and_enclosures_but_not_commentary(self):
        date = format_datetime(NOW, usegmt=True)
        xml = f'''\n  <?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/"><channel><item>
          <title>Δύο &amp;amp; Χειμώνες</title><link>https://example.org/diary</link>
          <pubDate>{date}</pubDate><category> Sponsored </category>
          <dc:creator>Έφη Άλφα</dc:creator>
          <description>11 min read</description>
          <enclosure url="https://example.org/audio.mp3" type="audio/mpeg"/>
        </item><item><title>Missing date</title><link>https://example.org/a</link></item></channel></rss>'''
        self.assertEqual(parse_feed(GASTRO, xml.encode()), [
            Article(GASTRO, 'Δύο & Χειμώνες', 'https://example.org/diary', NOW, ('Sponsored',), True, 'Έφη Άλφα')
        ])

    def test_empty_or_wrong_format_is_reported_as_a_feed_error(self):
        for xml in (b'<html/>', b'<rss><channel/></rss>'):
            with self.subTest(xml=xml), self.assertRaises(ValueError):
                parse_feed(MIXED, xml)

    def test_identity_ignores_tracking_but_keeps_meaningful_query_params(self):
        self.assertEqual(
            canonical_key('https://EXAMPLE.org/p/?id=42&utm_source=rss#start'),
            canonical_key('http://example.org/p?id=42'),
        )
        self.assertNotEqual(canonical_key('https://example.org/p?id=43'), canonical_key('https://example.org/p?id=42'))


class PlanTest(unittest.TestCase):
    def test_exclusions_precede_length_and_eligibility(self):
        entries = [
            article('sponsor', GASTRO, categories=(' SPONSORED ',)), article('news/audio/episode'),
            article('clip', media=True), article('watched?utm_source=rss'), article('old', age=170),
            article('future', age=-2), article('essay'), article('essay?utm_source=another', age=2),
        ]
        def not_needed(_):
            self.fail('Excluded or trusted items must not require a page fetch')
        decisions = plan_batch(entries, {'https://example.org/watched'}, NOW, NOW - timedelta(days=7), not_needed)
        self.assertEqual({d.article.title: d.reason for d in decisions}, {
            'sponsor': 'sponsored', 'news/audio/episode': 'non-text', 'clip': 'non-text',
            'watched?utm_source=rss': 'already published', 'old': 'outside window', 'future': 'future date',
            'essay': 'dedicated feed', 'essay?utm_source=another': 'duplicate',
        })
        self.assertEqual([d.article.title for d in decisions if d.publish], ['essay'])

    def test_publisher_specific_format_filters_preserve_reportage(self):
        outside = Source('Outside', 'https://outside.example/feed')
        smithsonian = Source('Smithsonian', 'https://smithsonian.example/feed')
        entries = [
            replace(article('adventure-travel/wadi-rum', outside), title='A Climber’s Guide to Wadi Rum'),
            replace(article('adventure-travel/montreal', outside, categories=(' Travel Guide ',)),
                    title='How Montreal Turns Winter Weather Colder Than Moscow Into an Outdoor Playground'),
            replace(article('adventure-travel/reporting', outside), title='The Long Decline of the Alpine Hut'),
            replace(article('outdoor-adventure/reporting', outside), title='The Last Guide to the Summit'),
            replace(article('history/auction-records', smithsonian),
                    title='From a Van Gogh Painting to a 535-Pound Fish, These Objects Shattered Auction Records in 2026'),
            replace(article('history/best-books', smithsonian), title='The Ten Best History Books of 2026'),
            replace(article('history/prohibition', smithsonian), title='During Prohibition, the U.S. Government Laced Industrial Alcohol'),
            replace(article('history/best-art', ESSAYS), title='The Ten Best Paintings of 2026'),
        ]
        consulted = []
        def long_enough(candidate):
            consulted.append(candidate.url)
            return LengthEvidence('publisher metadata', minutes=15)
        decisions = plan_batch(entries, set(), NOW, NOW - timedelta(days=7), long_enough)
        self.assertEqual([d.reason for d in decisions if not d.publish], ['service guide', 'service guide', 'roundup', 'roundup'])
        self.assertCountEqual(consulted, [entries[i].url for i in (2, 3, 6)])

    def test_lifo_book_release_catalogue_does_not_exclude_reviews_or_interviews(self):
        lifo = Source('LiFO', 'https://lifo.example/feed')
        entries = [
            replace(article('culture/vivlio/releases', lifo), title='100 βιβλία που μόλις κυκλοφόρησαν'),
            replace(article('culture/vivlio/review', lifo), title='10 βιβλία που άλλαξαν τη λογοτεχνία'),
            replace(article('culture/vivlio/interview', lifo), title='Σιλβέν Τεσόν: «Ο Όμηρος συνεχίζει να μας βοηθάει να ζήσουμε»'),
            replace(article('culture/vivlio/other-source', MIXED), title='100 βιβλία που μόλις κυκλοφόρησαν'),
        ]
        def measure(candidate):
            if candidate is entries[0]:
                self.fail('The release catalogue should be excluded before measuring length')
            return LengthEvidence('publisher metadata', words=2500)
        decisions = plan_batch(entries, set(), NOW, NOW - timedelta(days=7), measure)
        self.assertEqual(decisions[0].reason, 'book release catalogue')
        self.assertEqual([d.article for d in decisions if d.publish], entries[1:])

    def test_keeps_all_eligible_items_without_batch_or_source_caps(self):
        source_b, source_c = Source('B', 'https://b.example/rss', True), Source('C', 'https://c.example/rss', True)
        entries = [article(str(i), source, age=i) for i, source in enumerate(
            (ESSAYS, ESSAYS, ESSAYS, source_b, source_b, source_c, source_c), 1)]
        decisions = plan_batch(entries, set(), NOW, NOW - timedelta(days=7), lambda _: self.fail('trusted sources'))
        self.assertEqual([d.article.title for d in decisions if d.publish], list('1234567'))

    def test_unknown_length_needs_a_curated_source_or_exact_editorial_tag(self):
        quanta = Source('Quanta Magazine', 'https://quanta.example/rss')
        books = Source("The Books' Journal", 'https://books.example/rss')
        entries = [
            article('quanta', quanta), article('books', books), article('tagged', MIXED, categories=(' Long Reads ',)),
            article('near-miss', MIXED, categories=('Featured',)), article('known-short', MIXED, categories=('Feature',)),
            article('sponsored-feature', GASTRO, categories=('Sponsored', 'Feature')),
        ]
        def measure(candidate):
            if candidate.title == 'sponsored-feature':
                self.fail('Tags must not override a sponsored exclusion')
            if candidate.title == 'known-short':
                return LengthEvidence('publisher metadata', words=900)
            if candidate.title == 'books':
                return LengthEvidence('page unavailable: HTTP 403')
            return LengthEvidence('length unverified')
        decisions = plan_batch(entries, set(), NOW, NOW - timedelta(days=7), measure)
        self.assertEqual([d.article.title for d in decisions if d.publish], ['quanta', 'books', 'tagged'])
        self.assertTrue(all(d.basis == 'unknown length' for d in decisions if d.publish))
        self.assertIn('curated source', decisions[0].reason)
        self.assertIn('HTTP 403', decisions[1].reason)
        self.assertIn('publisher tag', decisions[2].reason)
        self.assertEqual(decisions[3].reason, 'length unverified')
        self.assertIn('below threshold', decisions[4].reason)
        self.assertEqual(decisions[5].reason, 'sponsored')

    def test_uses_length_evidence_without_padding_the_batch(self):
        pages = {
            'short': LengthEvidence('publisher metadata', minutes=9),
            'unknown': LengthEvidence('length unverified'),
            'long': LengthEvidence('publisher metadata', minutes=10),
            'also-long': LengthEvidence('article paragraphs', words=2000),
        }
        entries = [article(x, MIXED, age=i) for i, x in enumerate(pages, 1)]
        decisions = plan_batch(entries, set(), NOW, NOW - timedelta(days=7), lambda item: pages[item.title])
        self.assertEqual([d.article.title for d in decisions if d.publish], ['long', 'also-long'])
        self.assertIn('9 min', decisions[0].reason)
        self.assertEqual(decisions[1].reason, 'length unverified')


class MeasurementTest(unittest.TestCase):
    def test_article_metadata_inside_graph_and_not_website_metadata(self):
        html = '''<script type="application/ld+json">{"@graph":[
          {"@type":"WebSite","wordCount":9000},
          {"@type":"NewsArticle","timeRequired":"PT11M30S","wordCount":2100}]}</script>'''
        self.assertEqual(measure_page(html), LengthEvidence('publisher metadata', minutes=11.5))

    def test_counts_only_semantic_article_paragraphs_and_counts_greek(self):
        greek = escape('Λέξη ' * 2000)
        html = f'<nav><p>{greek}</p></nav><article><aside><p>{greek}</p></aside><p>{greek}<em>μία</em> λέξη</p></article>'
        self.assertEqual(measure_page(html), LengthEvidence('article paragraphs', words=2002))

    def test_paragraph_boundaries_dont_merge_and_nav_does_not_count(self):
        html = '<article><p>' + 'Λέξη ' * 1999 + 'μία</p><p>λέξη</p></article>'
        self.assertEqual(measure_page(html), LengthEvidence('article paragraphs', words=2001))
        self.assertEqual(measure_page('<main><p>' + 'λέξη ' * 4000 + '</p></main>').basis, 'length unverified')

    def test_publisher_body_class_selects_story_not_recommendations(self):
        html = ('<article><p>' + 'related ' * 5000 + '</p><div class="entry-content story"><p>'
                + 'word ' * 2100 + '</p></div></article>')
        self.assertEqual(measure_page(html, 'entry-content'), LengthEvidence('article paragraphs', words=2100))
        self.assertEqual(measure_page('<div class="not-entry-content"><p>' + 'word ' * 2100 + '</p></div>',
                                      'entry-content').basis, 'length unverified')

    def test_paywall_flag_blocks_counting_preview_paragraphs(self):
        html = '''<script type="application/ld+json">{"@type":"Article","isAccessibleForFree":false}</script>'''
        html += '<article><p>' + 'word ' * 2100 + '</p></article>'
        self.assertEqual(measure_page(html), LengthEvidence('paywall: length unverified'))
        self.assertEqual(measure_page('<article><p>Only a preview.</p></article>'), LengthEvidence('length unverified'))


if __name__ == '__main__':
    unittest.main()
