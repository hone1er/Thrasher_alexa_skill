"""Unit tests for thrasher feed parsing, caching, and video stream resolution."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
import requests

import thrasher

SAMPLE_RSS = """<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0">
  <channel>
    <title>Thrasher Magazine - Articles</title>
    <item>
      <title>Krooked&amp;#039;s &amp;quot;Rowdy&amp;quot; Video</title>
      <link>http://www.thrashermagazine.com/articles/videos/krooked-rowdy/</link>
      <description><![CDATA[<div class="K2FeedImage"><img src="/mediaV2/k2/items/cache/abc123_M.jpg" alt="Rowdy" /></div><div class="K2FeedIntroText">Heavy&nbsp;action &amp;amp; tricks in <em>SF</em>.</div>]]></description>
      <pubDate>Fri, 18 Dec 2026 08:50:00 -0800</pubDate>
    </item>
    <item>
      <title>No Image Video</title>
      <link>https://www.thrashermagazine.com/articles/videos/no-image/</link>
      <description><![CDATA[<div class="K2FeedIntroText">Simple description.</div>]]></description>
      <pubDate>Mon, 14 Dec 2026 09:00:00 -0800</pubDate>
    </item>
    <item>
      <title></title>
      <link>https://www.thrashermagazine.com/articles/videos/empty-title/</link>
      <description>Should be skipped</description>
    </item>
  </channel>
</rss>
"""

SAMPLE_HTML = """
<html>
  <body>
    <div class="main-content">
      <ul class="post-list">
        <li class="post-list-item">
          <div class="post-date">12/21/2026</div>
          <h4 class="post-title">
            <a class="post-title-link" href="/articles/videos/main-video/">Main &amp;#039;Video&amp;#039;</a>
          </h4>
          <div class="post-thumb-container">
            <img src="/mediaV2/k2/items/cache/main123_M.jpg?t=999" alt="Main Video" />
          </div>
          <div class="post-description">Fresh <em>hammers</em> from the streets.</div>
        </li>
        <li class="post-list-item">
          <h4 class="post-title">
            <a class="post-title-link" href="/{{link_url}}">{{{title_html}}}</a>
          </h4>
          <div class="post-description">{{{desc}}}</div>
        </li>
      </ul>
    </div>
    <div class="secondary-content">
      <ul class="post-list">
        <li class="post-list-item">
          <div class="post-date">12/22/2026</div>
          <h4 class="post-title">
            <a class="post-title-link" href="/articles/videos/duplicate/">Duplicate Secondary Video</a>
          </h4>
          <div class="post-thumb-container">
            <img src="/mediaV2/k2/items/cache/dup_M.jpg" alt="Dup" />
          </div>
          <div class="post-description">Should be ignored.</div>
        </li>
      </ul>
    </div>
  </body>
</html>
"""

SAMPLE_JW_PAYLOAD = {
    "playlist": [
        {
            "title": "Test JW Video",
            "duration": 421,
            "image": "https://cdn.jwplayer.com/v2/media/9jqEFgBB/poster.jpg?width=720",
            "sources": [
                {
                    "type": "application/vnd.apple.mpegurl",
                    "file": "https://cdn.jwplayer.com/manifests/9jqEFgBB.m3u8",
                },
                {
                    "type": "video/mp4",
                    "height": 406,
                    "width": 720,
                    "bitrate": 1200000,
                    "file": "https://cdn.jwplayer.com/videos/9jqEFgBB-406p.mp4",
                },
                {
                    "type": "video/mp4",
                    "height": 720,
                    "width": 1280,
                    "bitrate": 2400000,
                    "file": "https://cdn.jwplayer.com/videos/9jqEFgBB-720p.mp4",
                },
                {
                    "type": "video/mp4",
                    "height": 1080,
                    "width": 1920,
                    "bitrate": 4800000,
                    "file": "https://cdn.jwplayer.com/videos/9jqEFgBB-1080p.mp4",
                },
            ],
        }
    ]
}


@pytest.fixture(autouse=True)
def _reset_caches():
    thrasher.clear_caches()
    yield
    thrasher.clear_caches()


def _make_response(text: str = "", status_code: int = 200, url: str = "", json_data=None):
    resp = MagicMock()
    resp.status_code = status_code
    resp.text = text
    resp.url = url
    if json_data is not None:
        resp.json.return_value = json_data
    if status_code >= 400:
        resp.raise_for_status.side_effect = requests.HTTPError(f"HTTP {status_code}")
    else:
        resp.raise_for_status.return_value = None
    return resp


def test_clean_text_decodes_double_entities_and_normalizes_whitespace():
    raw = "  Krooked&amp;#039;s   &amp;quot;Rowdy&amp;quot;\xa0&amp;amp; Friends\n\tPart  "
    assert thrasher.clean_text(raw) == 'Krooked\'s "Rowdy" & Friends Part'


def test_parse_rss_feed_extracts_entries_and_upgrades_thumbnails():
    entries = thrasher.parse_rss_feed(SAMPLE_RSS)
    assert len(entries) == 2

    first = entries[0]
    assert first.title == 'Krooked\'s "Rowdy" Video'
    assert first.article_url == "https://www.thrashermagazine.com/articles/videos/krooked-rowdy/"
    assert first.description == "Heavy action & tricks in SF."
    assert first.published_date == "December 18, 2026"
    assert first.thumbnail_url == "https://www.thrashermagazine.com/mediaV2/k2/items/cache/abc123_M.jpg"
    assert first.large_image_url == "https://www.thrashermagazine.com/mediaV2/k2/items/cache/abc123_XL.jpg"

    second = entries[1]
    assert second.thumbnail_url == thrasher.THRASHER_FALLBACK_IMAGE_URL
    assert second.large_image_url == thrasher.THRASHER_FALLBACK_IMAGE_URL


def test_parse_videos_html_scopes_to_main_content_and_skips_templates():
    entries = thrasher.parse_videos_html(SAMPLE_HTML)
    assert len(entries) == 1
    entry = entries[0]
    assert entry.title == "Main 'Video'"
    assert entry.description == "Fresh hammers from the streets."
    assert entry.published_date == "December 21, 2026"
    assert entry.article_url == "https://www.thrashermagazine.com/articles/videos/main-video/"
    assert entry.thumbnail_url == "https://www.thrashermagazine.com/mediaV2/k2/items/cache/main123_M.jpg?t=999"
    assert entry.large_image_url == "https://www.thrashermagazine.com/mediaV2/k2/items/cache/main123_XL.jpg?t=999"


def test_fetch_recent_videos_uses_ttl_cache():
    session = MagicMock()
    session.get.return_value = _make_response(text=SAMPLE_RSS)

    first = thrasher.fetch_recent_videos(session=session)
    second = thrasher.fetch_recent_videos(session=session)

    assert first == second
    assert session.get.call_count == 1


def test_fetch_recent_videos_falls_back_to_html_on_rss_error():
    session = MagicMock()
    session.get.side_effect = [
        requests.ConnectionError("RSS down"),
        _make_response(text=SAMPLE_HTML),
    ]

    entries = thrasher.fetch_recent_videos(session=session)
    assert len(entries) == 1
    assert entries[0].title == "Main 'Video'"
    assert session.get.call_count == 2


def test_fetch_recent_videos_raises_when_rss_and_html_both_fail():
    session = MagicMock()
    session.get.side_effect = [
        _make_response(status_code=503),
        _make_response(status_code=500),
    ]

    with pytest.raises(thrasher.ThrasherFetchError):
        thrasher.fetch_recent_videos(session=session)


@pytest.mark.parametrize(
    ("html_text", "expected_provider", "expected_id", "expected_url"),
    [
        (
            '{"heroVideoProvider":"jw","heroVideoId":"9jqEFgBB"}',
            "jw",
            "9jqEFgBB",
            "https://www.thrashermagazine.com/v/1",
        ),
        (
            '<iframe src="https://www.thrashermagazine.com/Embed.php?ooyalaId=M2lDWT8m&Remote=1"></iframe>',
            "jw",
            "M2lDWT8m",
            "https://www.thrashermagazine.com/v/1",
        ),
        (
            '<video controls><source src="https://cdn.example.com/clip.mp4" type="video/mp4"></video>',
            "direct",
            None,
            "https://www.thrashermagazine.com/v/1",
        ),
        (
            '<iframe src="https://www.youtube.com/embed/XLzTsJepLb0?si=abc"></iframe>',
            "youtube",
            "XLzTsJepLb0",
            "https://www.youtube.com/watch?v=XLzTsJepLb0",
        ),
        (
            '<iframe src="https://player.vimeo.com/video/123456789"></iframe>',
            "vimeo",
            "123456789",
            "https://vimeo.com/123456789",
        ),
        (
            "<html><body><p>No video here.</p></body></html>",
            "unknown",
            None,
            "https://www.thrashermagazine.com/v/1",
        ),
    ],
)
def test_extract_video_source_from_article(html_text, expected_provider, expected_id, expected_url):
    info = thrasher.extract_video_source_from_article(
        html_text,
        "https://www.thrashermagazine.com/v/1",
    )
    assert info["provider"] == expected_provider
    assert info.get("media_id") == expected_id
    assert info["external_url"] == expected_url


def test_select_best_jw_source_prefers_720p_mp4():
    url, mime, poster, duration = thrasher.select_best_jw_source(SAMPLE_JW_PAYLOAD)
    assert url == "https://cdn.jwplayer.com/videos/9jqEFgBB-720p.mp4"
    assert mime == "video/mp4"
    assert poster == "https://cdn.jwplayer.com/v2/media/9jqEFgBB/poster.jpg?width=720"
    assert duration == 421


def test_select_best_jw_source_picks_smallest_mp4_when_all_above_limit():
    payload = {
        "playlist": [
            {
                "sources": [
                    {
                        "type": "video/mp4",
                        "height": 1440,
                        "file": "https://cdn.jwplayer.com/videos/x-1440p.mp4",
                    },
                    {
                        "type": "video/mp4",
                        "height": 1080,
                        "file": "https://cdn.jwplayer.com/videos/x-1080p.mp4",
                    },
                ]
            }
        ]
    }
    url, mime, _, _ = thrasher.select_best_jw_source(payload, max_height=720)
    assert url == "https://cdn.jwplayer.com/videos/x-1080p.mp4"
    assert mime == "video/mp4"


def test_select_best_jw_source_falls_back_to_hls():
    payload = {
        "playlist": [
            {
                "sources": [
                    {
                        "type": "application/vnd.apple.mpegurl",
                        "file": "https://cdn.jwplayer.com/manifests/only-hls.m3u8",
                    }
                ]
            }
        ]
    }
    url, mime, _, _ = thrasher.select_best_jw_source(payload)
    assert url == "https://cdn.jwplayer.com/manifests/only-hls.m3u8"
    assert mime == "application/vnd.apple.mpegurl"


def test_resolve_video_stream_resolves_jw_redirect_and_caches():
    article_url = "https://www.thrashermagazine.com/articles/videos/braden-hoban/"
    final_cdn_url = "https://videos-cloudfront.jwpsrv.com/abc/wflGFUfJ-720p.mp4"
    session = MagicMock()
    session.get.side_effect = [
        _make_response(text='{"heroVideoProvider":"jw","heroVideoId":"9jqEFgBB"}'),
        _make_response(json_data=SAMPLE_JW_PAYLOAD),
    ]
    session.head.return_value = _make_response(status_code=200, url=final_cdn_url)

    stream = thrasher.resolve_video_stream(article_url, session=session)
    cached_stream = thrasher.resolve_video_stream(article_url, session=session)

    assert stream == cached_stream
    assert stream.playable is True
    assert stream.provider == "jw"
    assert stream.stream_url == final_cdn_url
    assert stream.mime_type == "video/mp4"
    assert stream.duration_seconds == 421
    assert session.get.call_count == 2
    assert session.head.call_count == 1


def test_resolve_video_stream_keeps_original_url_if_head_fails():
    article_url = "https://www.thrashermagazine.com/articles/videos/head-fail/"
    session = MagicMock()
    session.get.side_effect = [
        _make_response(text='{"heroVideoProvider":"jw","heroVideoId":"9jqEFgBB"}'),
        _make_response(json_data=SAMPLE_JW_PAYLOAD),
    ]
    session.head.side_effect = requests.Timeout("HEAD timed out")

    stream = thrasher.resolve_video_stream(article_url, session=session)
    assert stream.playable is True
    assert stream.stream_url == "https://cdn.jwplayer.com/videos/9jqEFgBB-720p.mp4"


def test_resolve_video_stream_marks_youtube_and_vimeo_unplayable():
    session = MagicMock()
    session.get.side_effect = [
        _make_response(text='<iframe src="https://www.youtube.com/embed/XLzTsJepLb0"></iframe>'),
        _make_response(text='<iframe src="https://player.vimeo.com/video/424242"></iframe>'),
    ]

    yt_stream = thrasher.resolve_video_stream("https://www.thrashermagazine.com/yt/", session=session)
    assert yt_stream.playable is False
    assert yt_stream.provider == "youtube"
    assert yt_stream.stream_url is None
    assert yt_stream.external_url == "https://www.youtube.com/watch?v=XLzTsJepLb0"

    vimeo_stream = thrasher.resolve_video_stream("https://www.thrashermagazine.com/vm/", session=session)
    assert vimeo_stream.playable is False
    assert vimeo_stream.provider == "vimeo"
    assert vimeo_stream.external_url == "https://vimeo.com/424242"
