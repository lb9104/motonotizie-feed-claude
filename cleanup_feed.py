#!/usr/bin/env python3
"""Pulisce il feed rimuovendo articoli con titoli non validi.
Uso: python3 -I cleanup_feed.py
"""
import os, re
import xml.etree.ElementTree as ET
from urllib.parse import urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
FEEDS = ["feed_notizie_totale.xml", "feed_notizie_filtrate.xml"]

def is_valid_title(title, link):
    """Check if title is valid."""
    if not title or len(title) < 10:
        return False
    if title == link:
        return False
    # Check if title is just the first word of URL slug
    link_slug = link.split("/")[-1].split("-")[0] if link else ""
    if link_slug and title.lower() == link_slug.lower():
        return False
    # Check if title is suspiciously short with many spaces (likely incomplete)
    if len(title.split()) <= 2 and len(title) < 20:
        return False
    return True

def main():
    for feed_name in FEEDS:
        path = os.path.join(HERE, feed_name)
        if not os.path.exists(path):
            print(f"Skipping {feed_name} (not found)")
            continue

        root = ET.parse(path).getroot()
        channel = root.find("channel")
        items = channel.findall("item")

        print(f"\n=== {feed_name} ===")
        print(f"Before: {len(items)} items")

        # Filter out invalid items
        valid_items = []
        removed = []
        for item in items:
            title = item.findtext("title", "")
            link = item.findtext("link", "")
            if is_valid_title(title, link):
                valid_items.append(item)
            else:
                removed.append((title[:50], link[:60]))

        # Replace items in channel
        for item in items:
            channel.remove(item)
        for item in valid_items:
            channel.append(item)

        # Save
        ET.indent(root)
        ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)

        print(f"After: {len(valid_items)} items")
        print(f"Removed: {len(removed)}")
        for title, link in removed[:5]:
            print(f"  - {title} | {link}")
        if len(removed) > 5:
            print(f"  ... and {len(removed) - 5} more")

if __name__ == "__main__":
    main()
