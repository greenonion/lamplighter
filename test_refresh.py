import unittest
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from preview import Article, Source
from refresh import merge_feed, refresh_file


EXISTING = b'''<?xml version='1.0' encoding='utf-8'?>
<rss xmlns:atom="http://www.w3.org/2005/Atom" version="2.0">
  <channel>
    <title>The Lamplighter</title>
    <link>https://press.example/lamplighter/</link>
    <atom:link href="https://press.example/lamplighter/lamplighter.xml" rel="self" type="application/rss+xml" />
    <description>Long reads.</description>
    <pubDate>Fri, 18 Dec 2026 10:00:00 GMT</pubDate>
    <image><url>https://press.example/lamplighter/lantern.png</url><title>The Lamplighter</title><link>https://press.example/lamplighter/</link></image>
    <item>
      <title>Old Press \xc2\xb7 An older story</title><link>https://press.example/old/</link>
      <guid isPermaLink="true">https://press.example/old/</guid>
      <pubDate>Fri, 18 Dec 2026 10:00:00 GMT</pubDate>
    </item>
  </channel>
</rss>\n'''
NOW = datetime(2026, 12, 19, 9, tzinfo=timezone.utc)
SOURCE = Source('Η εφημερίδα', 'https://other.example/feed?category=essays&lang=el')
YESTERDAY = Article(SOURCE, 'Κείμενο & κριτική', 'https://other.example/yesterday', NOW - timedelta(hours=25))
TODAY = Article(SOURCE, 'Μια νέα ιστορία', 'https://other.example/today', NOW - timedelta(hours=1), author='Έφη Άλφα')
DUPLICATE = Article(SOURCE, 'Changed title', 'https://press.example/old?utm_source=rss', NOW)


class RefreshTest(unittest.TestCase):
    def test_merge_adds_only_new_items_and_keeps_reader_metadata(self):
        data, added = merge_feed(EXISTING, [YESTERDAY, DUPLICATE, TODAY, TODAY], NOW)
        self.assertEqual(added, 2)
        old = ET.fromstring(EXISTING).find('channel')
        current = ET.fromstring(data).find('channel')
        added_today, added_yesterday, kept = current.findall('item')
        self.assertEqual(added_today.findtext('title'), 'Η εφημερίδα · Μια νέα ιστορία')
        self.assertEqual(added_today.findtext('{http://purl.org/dc/elements/1.1/}creator'), 'Έφη Άλφα')
        self.assertEqual(added_today.findtext('pubDate'), format_datetime(TODAY.published, usegmt=True))
        self.assertEqual(added_today.findtext('guid'), TODAY.url)
        self.assertEqual(added_today.find('source').get('url'), SOURCE.url)
        self.assertIsNone(added_today.find('description'))
        self.assertEqual(added_yesterday.findtext('title'), 'Η εφημερίδα · Κείμενο & κριτική')
        self.assertIsNone(added_yesterday.find('{http://purl.org/dc/elements/1.1/}creator'))
        self.assertEqual(current.findtext('pubDate'), format_datetime(TODAY.published, usegmt=True))
        self.assertEqual(current.findtext('lastBuildDate'), format_datetime(NOW, usegmt=True))
        self.assertEqual(current.find('image/url').text, old.find('image/url').text)
        self.assertEqual(current.find('{http://www.w3.org/2005/Atom}link').attrib,
                         old.find('{http://www.w3.org/2005/Atom}link').attrib)
        self.assertEqual([(child.tag, child.text, child.attrib) for child in kept],
                         [(child.tag, child.text, child.attrib) for child in old.find('item')])

    def test_second_run_does_not_change_rss_bytes_or_rewrite_file(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'feed.xml'
            path.write_bytes(EXISTING)
            self.assertEqual(refresh_file(path, [TODAY], NOW), 1)
            first = path.read_bytes()
            stamp = path.stat().st_mtime_ns
            self.assertEqual(refresh_file(path, [TODAY], NOW + timedelta(days=1)), 0)
            self.assertEqual(path.read_bytes(), first)
            self.assertEqual(path.stat().st_mtime_ns, stamp)

    def test_older_addition_does_not_move_channel_date_backwards(self):
        data, added = merge_feed(EXISTING, [YESTERDAY], NOW)
        self.assertEqual(added, 1)
        self.assertEqual(ET.fromstring(data).findtext('./channel/pubDate'), 'Fri, 18 Dec 2026 10:00:00 GMT')

    def test_invalid_feed_is_not_overwritten(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'feed.xml'
            invalid = b'<rss><broken>'
            path.write_bytes(invalid)
            with self.assertRaises(ET.ParseError):
                refresh_file(path, [TODAY], NOW)
            self.assertEqual(path.read_bytes(), invalid)


if __name__ == '__main__':
    unittest.main()
