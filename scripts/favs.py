#!/usr/bin/env python3
# SPDX-License-Identifier: CC0-1.0
"""Fetch the songs last added to a YouTube playlist, with their sleeves.

    favs.py CONFIG CACHE TARGET MEDIA

Reads the playlist named in CONFIG (favs.json) through the YouTube Data API,
with the key in YOUTUBE_API_KEY, and writes TARGET, which the theme's
decorate.py sets above the record shelf, and the pictures it names, by their
digest, into MEDIA. CACHE is a directory kept between runs.

A song's picture is the front cover the Cover Art Archive holds for its album,
found by name in MusicBrainz, and otherwise its YouTube thumbnail. A song that
YouTube made from a release ("<artist> - Topic") names its album in its
description; for any other video the song is looked for by its title.
CONFIG's "sleeves" corrects a song by hand: a video id with the address or id
of a MusicBrainz release group, or "youtube" for the thumbnail.

The site is built without the songs, or with those of the last run, when a
service does not answer: a failure here never stops a build. YouTube's data
may be kept for 30 days, so what the last run left is used for 25 at most, and
the week in TARGET makes the site deploy again at least weekly.
"""
import datetime
import hashlib
import json
import os
import pathlib
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://www.googleapis.com/youtube/v3/playlistItems"
MUSICBRAINZ = "https://musicbrainz.org/ws/2/"
COVERS = "https://coverartarchive.org/release-group/"
# MusicBrainz asks every client to name itself with a way to reach its maker.
USER_AGENT = "forest-favs/1.0 ( https://github.com/ryoryoryo3838/miya-lis.net )"
KEEP_DAYS = 25
# An album not found is looked for again after a while: new ones get added.
RETRY_DAYS = 7
# MusicBrainz is often busy. Past this many seconds the songs left show their
# thumbnail, and the next run looks their albums up.
PATIENCE = 180
STARTED = time.monotonic()
UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


class Unavailable(Exception):
    """A service did not answer; worth another try on the next run."""


def fetch(url, tries=1):
    """The body at url, or None if there is nothing there."""
    reason = ""
    for attempt in range(tries):
        if attempt:
            time.sleep(3 * attempt)
        try:
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return None
            reason = "HTTP %d" % error.code
        except OSError as error:
            reason = type(error).__name__
    raise Unavailable(reason)  # never the address, which carries the key


def playlist_songs(playlist, key, count):
    """The playlist's songs, the last added first."""
    items, page = [], ""
    while True:
        query = {"part": "snippet", "playlistId": playlist, "maxResults": 50, "key": key}
        if page:
            query["pageToken"] = page
        body = fetch(API + "?" + urllib.parse.urlencode(query), tries=3)
        if body is None:
            raise Unavailable("no such playlist")
        answer = json.loads(body)
        items += [item["snippet"] for item in answer["items"]]
        page = answer.get("nextPageToken")
        if not page:
            break
    # A private or deleted video keeps its place but has no owner.
    items = [item for item in items if item.get("videoOwnerChannelTitle")]
    items.sort(key=lambda item: item["position"])
    items.sort(key=lambda item: item["publishedAt"], reverse=True)
    return items[:count]


def plain(text):
    return re.sub(r"[\W_]", "", text.casefold())


def search(kind, query):
    time.sleep(1.1)  # MusicBrainz takes one request a second
    url = MUSICBRAINZ + kind + "?" + urllib.parse.urlencode({"fmt": "json", "limit": 25, "query": query})
    answer = json.loads(fetch(url, tries=5) or b"{}")
    if "error" in answer:
        raise Unavailable
    return answer.get(kind + "s", [])


def quoted(text):
    return '"%s"' % text.replace("\\", "\\\\").replace('"', '\\"')


def credited(credits):
    """Every name the credited artists go by, since YouTube often romanises."""
    names = set()
    for credit in credits:
        artist = credit["artist"]
        names.update([credit["name"], artist["name"], artist.get("sort-name", "")])
        names.update(alias["name"] for alias in artist.get("aliases") or [])
    return {plain(name) for name in names} - {""}


def released_album(song):
    """The release group of a song YouTube made from a release."""
    # "Provided to YouTube by …", "<song> · <artist> · …", "<album>", "℗ …"
    parts = song["description"].split("\n\n")
    if len(parts) < 3 or not parts[0].startswith("Provided to YouTube by"):
        return None
    album = parts[2].strip()
    artists = {plain(name) for name in parts[1].split(" · ")[1:] + [song["artist"]]}
    released = re.search(r"^Released on: (\d{4}-\d\d-\d\d)$", song["description"], re.M)
    found = []
    for group in search("release-group", "releasegroup:" + quoted(album)):
        if plain(group["title"]) != plain(album):
            continue
        by_name = bool(artists & credited(group["artist-credit"]))
        # The same title out on the same day is the same album, under a name
        # MusicBrainz does not know the artist by.
        same_day = bool(released) and group.get("first-release-date") == released.group(1)
        if by_name or same_day:
            found.append((not by_name, not same_day, group["id"]))
    return min(found)[2] if found else None


def song_names(title, channel):
    """The song and the artists a video's title may name."""
    quote = re.search(r"[「『](.+?)[」』]", title)
    if quote:
        before = re.sub(r"【.*?】|#\s*\d+", "", title[:quote.start()]).strip()
        return quote.group(1), [before, channel]
    title = re.sub(r"[(\[【][^)\]】]*(?:official|video|audio|mv|music)[^)\]】]*[)\]】].*$|-music video-", "", title, flags=re.I).strip()
    parts = re.split(r"\s+[-/–]\s+", title, maxsplit=1)
    return (parts[1], [parts[0], channel]) if len(parts) == 2 else (title, [channel])


def video_album(song):
    """The release group of a song that a video shows: its first album, or EP
    or single if it is on none."""
    title, artists = song_names(song["title"], song["artist"])
    for artist in filter(None, artists):
        found = []
        for recording in search("recording", "recording:%s AND artist:%s" % (quoted(title), quoted(artist))):
            if plain(recording["title"]) != plain(title):
                continue
            for release in recording.get("releases", []):
                group = release["release-group"]
                if not group.get("secondary-types"):  # no compilation, live album or soundtrack
                    rank = {"Album": 0, "EP": 1, "Single": 2}.get(group.get("primary-type"), 3)
                    found.append((rank, release.get("date") or "9999", group["id"]))
        if found:
            return min(found)[2]
    return None


def store(media, body):
    if not body or not body.startswith(b"\xff\xd8\xff"):
        return None
    name = hashlib.sha256(body).hexdigest() + ".jpg"
    (media / name).write_bytes(body)
    return name


def sleeve(song, chosen, cache, media, today):
    """The name of the song's sleeve among the pictures, or None."""
    if chosen == "youtube":
        return None
    if chosen:
        chosen = UUID.search(chosen)
        if not chosen:
            print("favs.py: a sleeve in favs.json is neither a release group nor \"youtube\"")
            return None
        chosen = chosen.group(0)
    known = cache.get(song["id"], {})
    if known.get("picture") and (media / known["picture"]).is_file() and (not chosen or known["album"] == chosen):
        return known["picture"]
    if not chosen and known.get("looked") and (today - datetime.date.fromisoformat(known["looked"])).days < RETRY_DAYS:
        return None
    if time.monotonic() > PATIENCE + STARTED:
        return None
    try:
        album = chosen or (released_album(song) if song["topic"] else video_album(song))
        picture = store(media, fetch(COVERS + album + "/front-500", tries=3)) if album else None
    except Unavailable:
        return None  # not remembered, so the next run looks again
    cache[song["id"]] = {"album": album, "picture": picture, "looked": today.isoformat()}
    return picture


def thumbnail(song, media):
    # The other sizes are 4:3, with black bars that a square cut would keep.
    for size in ("maxres", "medium"):
        if size in song["thumbnails"]:
            try:
                picture = store(media, fetch(song["thumbnails"][size]["url"], tries=2))
            except Unavailable:
                continue
            if picture:
                return picture
    return None


def gather(config, key, cache, media, today):
    songs, sources = [], []
    items = playlist_songs(config["playlist"], key, config["count"])
    for item in items:
        channel = item["videoOwnerChannelTitle"]
        song = {"id": item["resourceId"]["videoId"], "title": item["title"], "description": item["description"],
                "topic": channel.endswith(" - Topic"), "artist": channel.removesuffix(" - Topic"),
                "thumbnails": item["thumbnails"]}
        source = "Cover Art Archive"
        picture = sleeve(song, config.get("sleeves", {}).get(song["id"]), cache, media, today)
        if not picture:
            source = "YouTube"
            picture = thumbnail(song, media)
        if picture and source not in sources:
            sources.append(source)
        songs.append({"title": song["title"], "artist": song["artist"],
                      "url": "https://www.youtube.com/watch?v=" + song["id"],
                      "picture": "/media/" + picture if picture else None})
    print("favs.py: %d songs, %d with a sleeve" % (len(songs), sum(bool(cache.get(item["resourceId"]["videoId"], {}).get("picture")) for item in items)))
    return {"playlist": "https://www.youtube.com/playlist?list=" + config["playlist"],
            "week": "%d-W%02d" % today.isocalendar()[:2], "sources": sorted(sources), "songs": songs}


def main():
    config_path, cache_dir, target, media_out = map(pathlib.Path, sys.argv[1:5])
    config = json.loads(config_path.read_text(encoding="utf-8"))
    today = datetime.datetime.now(datetime.timezone.utc).date()
    media = cache_dir / "media"
    media.mkdir(parents=True, exist_ok=True)
    state_path = cache_dir / "state.json"
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {"albums": {}}
    key = os.environ.get("YOUTUBE_API_KEY")
    if not key:
        print("favs.py: YOUTUBE_API_KEY is not set; the site is built without the songs")
        return
    try:
        favs = gather(config, key, state["albums"], media, today)
        state["last"] = {"date": today.isoformat(), "favs": favs}
    except Unavailable as reason:
        last = state.get("last")
        if not last or (today - datetime.date.fromisoformat(last["date"])).days > KEEP_DAYS:
            state.pop("last", None)
            favs = None
            print("::warning::favs.py: YouTube did not answer (%s); the site is built without the songs" % reason)
        else:
            favs = last["favs"]
            print("::warning::favs.py: YouTube did not answer (%s); the songs are those of %s" % (reason, last["date"]))

    shown = [pathlib.PurePosixPath(song["picture"]).name for song in favs["songs"] if song["picture"]] if favs else []
    # Only what the songs on show need is kept: a thumbnail is YouTube's data.
    sleeves = {album["picture"] for album in state["albums"].values() if album["picture"]}
    for picture in media.iterdir():
        if picture.name not in sleeves and picture.name not in shown:
            picture.unlink()
    state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    if favs:
        media_out.mkdir(parents=True, exist_ok=True)
        for name in shown:
            (media_out / name).write_bytes((media / name).read_bytes())
        target.write_text(json.dumps(favs, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")


if __name__ == "__main__":
    main()
