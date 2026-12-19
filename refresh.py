"""Add newly qualifying articles to the Lamplighter's RSS snapshot."""

import argparse
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime, parsedate_to_datetime
from pathlib import Path
from stat import S_IMODE
from tempfile import TemporaryDirectory
from typing import Iterable
from xml.etree import ElementTree as ET

from preview import (
    Article, DC_NAMESPACE, DEFAULT_DAYS, ROOT, canonical_key, collect_articles, existing_links,
    inspect_page, plan_batch, trial_sources,
)


def set_element(parent: ET.Element, tag: str, text: str, **attributes: str) -> None:
    element = parent.find(tag)
    if element is None:
        element = ET.SubElement(parent, tag, attributes)
    element.text = text


def rss_date(date: datetime) -> str:
    return format_datetime(date.astimezone(timezone.utc), usegmt=True)


def article_item(article: Article) -> ET.Element:
    item = ET.Element('item')
    set_element(item, 'title', f'{article.source.name} · {article.title}')
    set_element(item, 'link', article.url)
    set_element(item, 'guid', article.url, isPermaLink='true')
    set_element(item, 'pubDate', rss_date(article.published))
    if article.author:
        set_element(item, f'{{{DC_NAMESPACE}}}creator', article.author)
    set_element(item, 'category', article.source.name)
    set_element(item, 'source', article.source.name, url=article.source.url)
    return item


def merge_feed(data: bytes, articles: Iterable[Article], now: datetime) -> tuple[bytes, int]:
    root = ET.fromstring(data)
    channel = root.find('channel')
    if root.tag != 'rss' or root.get('version') != '2.0' or channel is None:
        raise ValueError('expected an existing RSS 2.0 channel')
    seen = {canonical_key(url) for url in existing_links(root)}
    added: list[Article] = []
    for article in sorted(articles, key=lambda a: a.published, reverse=True):
        key = canonical_key(article.url)
        if key not in seen:
            seen.add(key)
            added.append(article)
    if not added:
        return data, 0

    dates = [article.published for article in added]
    for existing in [channel.find('pubDate'), *channel.findall('item/pubDate')]:
        if existing is not None and existing.text:
            date = parsedate_to_datetime(existing.text)
            dates.append(date if date.tzinfo else date.replace(tzinfo=timezone.utc))
    set_element(channel, 'pubDate', rss_date(max(dates)))
    start = next((index for index, child in enumerate(channel) if child.tag == 'item'), len(channel))
    if channel.find('lastBuildDate') is None:
        channel.insert(start, ET.Element('lastBuildDate'))
        start += 1
    set_element(channel, 'lastBuildDate', rss_date(now))
    # Keep newly added items first without pretending their publication dates are newer.
    for index, article in enumerate(added, start):
        channel.insert(index, article_item(article))

    ET.register_namespace('atom', 'http://www.w3.org/2005/Atom')
    ET.register_namespace('dc', DC_NAMESPACE)
    ET.indent(root, space='  ')
    updated = ET.tostring(root, encoding='utf-8', xml_declaration=True) + b'\n'
    ET.fromstring(updated)
    return updated, len(added)


def refresh_file(path: Path, articles: Iterable[Article], now: datetime) -> int:
    updated, count = merge_feed(path.read_bytes(), articles, now)
    if count:
        with TemporaryDirectory(dir=path.parent) as tmp:
            replacement = Path(tmp) / path.name
            replacement.write_bytes(updated)
            replacement.chmod(S_IMODE(path.stat().st_mode))
            replacement.replace(path)
    return count


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--feed', type=Path, default=ROOT / 'lamplighter.xml', help='existing RSS file to refresh')
    args = parser.parse_args(argv)
    now = datetime.now(timezone.utc)
    published = existing_links(ET.parse(args.feed).getroot())
    sources = trial_sources()
    articles, errors = collect_articles(sources)
    for source, error in errors.items():
        print(f'Feed unavailable: {source}: {error}')
    if not articles:
        print('No feeds supplied candidates. RSS left unchanged.')
        return 1
    decisions = plan_batch(articles, published, now, now - timedelta(days=DEFAULT_DAYS), inspect_page)
    selected = [d for d in decisions if d.publish]
    count = refresh_file(args.feed, (d.article for d in selected), now)
    print(f'{len(sources) - len(errors)}/{len(sources)} feeds loaded. Added {count} article(s).')
    for decision in selected:
        article = decision.article
        print(f'  {article.source.name} · {article.title} [{decision.reason}]')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
