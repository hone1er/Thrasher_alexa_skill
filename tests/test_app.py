"""Integration tests invoking app.lambda_handler with realistic Alexa JSON envelopes."""

from __future__ import annotations

from unittest.mock import patch

import pytest

import app
import thrasher
from thrasher import VideoEntry, VideoStream

VIDEOS = [
    VideoEntry(
        title='Bones & "Allies" <Part 1>',
        description="Big rails & gaps <unbelievable>.",
        article_url="https://www.thrashermagazine.com/articles/videos/bones-part-1/",
        thumbnail_url="https://www.thrashermagazine.com/media/bones_M.jpg",
        large_image_url="https://www.thrashermagazine.com/media/bones_XL.jpg",
        published_date="December 21, 2026",
    ),
    VideoEntry(
        title="YouTube Premier",
        description="A full-length video hosted on YouTube.",
        article_url="https://www.thrashermagazine.com/articles/videos/yt-premier/",
        thumbnail_url="https://www.thrashermagazine.com/media/yt_M.jpg",
        large_image_url="https://www.thrashermagazine.com/media/yt_XL.jpg",
        published_date="December 18, 2026",
    ),
    VideoEntry(
        title="Third Video",
        description="Street madness.",
        article_url="https://www.thrashermagazine.com/articles/videos/third/",
        thumbnail_url="https://www.thrashermagazine.com/media/third_M.jpg",
        large_image_url="https://www.thrashermagazine.com/media/third_XL.jpg",
        published_date="December 15, 2026",
    ),
]


def _build_envelope(
    request: dict,
    *,
    interfaces: dict | None = None,
    session_attributes: dict | None = None,
    user_id: str = "amzn1.ask.account.TESTUSER",
    is_new: bool = False,
) -> dict:
    return {
        "version": "1.0",
        "session": {
            "new": is_new,
            "sessionId": f"amzn1.echo-api.session.{user_id}",
            "application": {"applicationId": "amzn1.ask.skill.test"},
            "user": {"userId": user_id},
            "attributes": session_attributes if session_attributes is not None else {},
        },
        "context": {
            "System": {
                "application": {"applicationId": "amzn1.ask.skill.test"},
                "user": {"userId": user_id},
                "device": {
                    "deviceId": "amzn1.ask.device.test",
                    "supportedInterfaces": interfaces if interfaces is not None else {},
                },
            }
        },
        "request": request,
    }


def _launch_request() -> dict:
    return {
        "type": "LaunchRequest",
        "requestId": "req-launch",
        "timestamp": "2026-12-22T19:00:00Z",
        "locale": "en-US",
    }


def _intent_request(name: str) -> dict:
    return {
        "type": "IntentRequest",
        "requestId": f"req-{name}",
        "timestamp": "2026-12-22T19:00:00Z",
        "locale": "en-US",
        "intent": {"name": name, "confirmationStatus": "NONE"},
    }


def _apl_event(arguments: list[str]) -> dict:
    return {
        "type": "Alexa.Presentation.APL.UserEvent",
        "requestId": "req-apl-event",
        "timestamp": "2026-12-22T19:00:00Z",
        "locale": "en-US",
        "token": "thrasherBrowseToken",
        "arguments": arguments,
    }


def _session_ended_request() -> dict:
    return {
        "type": "SessionEndedRequest",
        "requestId": "req-end",
        "timestamp": "2026-12-22T19:00:00Z",
        "locale": "en-US",
        "reason": "USER_INITIATED",
    }


def _state(index: int = 0) -> dict:
    return {
        "videos": [video.to_dict() for video in VIDEOS],
        "current_index": index,
    }


@pytest.fixture
def mock_fetch():
    with patch("thrasher.fetch_recent_videos", return_value=list(VIDEOS)) as mocked:
        yield mocked


def test_launch_audio_only_escapes_ssml_and_builds_standard_card(mock_fetch):
    event = _build_envelope(_launch_request(), interfaces={}, is_new=True)
    res = app.lambda_handler(event, None)

    ssml = res["response"]["outputSpeech"]["ssml"]
    assert "Bones &amp; \"Allies\" &lt;Part 1&gt;" in ssml
    assert "Big rails &amp; gaps &lt;unbelievable&gt;" in ssml
    assert "Would you like to hear the next video?" in ssml
    assert res["response"]["shouldEndSession"] is False
    assert "reprompt" in res["response"]
    assert "directives" not in res["response"]

    card = res["response"]["card"]
    assert card["type"] == "Standard"
    assert card["title"] == 'Bones & "Allies" <Part 1>'
    assert "Watch online: https://www.thrashermagazine.com/articles/videos/bones-part-1/" in card["text"]
    assert card["image"]["smallImageUrl"] == VIDEOS[0].thumbnail_url
    assert card["image"]["largeImageUrl"] == VIDEOS[0].large_image_url

    assert res["sessionAttributes"]["current_index"] == 0
    assert len(res["sessionAttributes"]["videos"]) == 3


def test_launch_screen_device_adds_apl_browse_directive(mock_fetch):
    event = _build_envelope(
        _launch_request(),
        interfaces={"VideoApp": {}, "Alexa.Presentation.APL": {}},
        is_new=True,
    )
    res = app.lambda_handler(event, None)

    assert "say play to watch this video" in res["response"]["outputSpeech"]["ssml"].lower()
    directives = res["response"]["directives"]
    assert len(directives) == 1
    assert directives[0]["type"] == "Alexa.Presentation.APL.RenderDocument"
    assert directives[0]["token"] == "thrasherBrowseToken"
    assert directives[0]["datasources"]["video"]["title"] == VIDEOS[0].title
    assert directives[0]["datasources"]["video"]["indexDisplay"] == 1
    assert directives[0]["datasources"]["video"]["hasPrevious"] is False
    assert directives[0]["datasources"]["video"]["hasNext"] is True


def test_latest_video_intent_one_shot(mock_fetch):
    event = _build_envelope(_intent_request("LatestVideoIntent"), is_new=True)
    res = app.lambda_handler(event, None)
    assert "newest video on Thrasher Magazine" in res["response"]["outputSpeech"]["ssml"]
    assert res["sessionAttributes"]["current_index"] == 0


@pytest.mark.parametrize("intent_name", ["AMAZON.YesIntent", "YesIntent", "AMAZON.NextIntent"])
def test_next_intents_advance_and_handle_end_of_list(intent_name):
    event = _build_envelope(_intent_request(intent_name), session_attributes=_state(0))
    res = app.lambda_handler(event, None)
    assert res["sessionAttributes"]["current_index"] == 1
    assert "YouTube Premier" in res["response"]["outputSpeech"]["ssml"]

    # Advancing past the final video should not raise StopIteration
    end_event = _build_envelope(_intent_request(intent_name), session_attributes=_state(2))
    end_res = app.lambda_handler(end_event, None)
    assert end_res["sessionAttributes"]["current_index"] == 2
    assert "That's all 3" in end_res["response"]["outputSpeech"]["ssml"]
    assert end_res["response"]["shouldEndSession"] is False


def test_previous_repeat_and_start_over_intents():
    at_start = app.lambda_handler(
        _build_envelope(_intent_request("AMAZON.PreviousIntent"), session_attributes=_state(0)),
        None,
    )
    assert "already at the newest video" in at_start["response"]["outputSpeech"]["ssml"]
    assert at_start["sessionAttributes"]["current_index"] == 0

    prev = app.lambda_handler(
        _build_envelope(_intent_request("AMAZON.PreviousIntent"), session_attributes=_state(2)),
        None,
    )
    assert prev["sessionAttributes"]["current_index"] == 1
    assert "YouTube Premier" in prev["response"]["outputSpeech"]["ssml"]

    repeat = app.lambda_handler(
        _build_envelope(_intent_request("AMAZON.RepeatIntent"), session_attributes=_state(1)),
        None,
    )
    assert repeat["sessionAttributes"]["current_index"] == 1
    assert "YouTube Premier" in repeat["response"]["outputSpeech"]["ssml"]

    restart = app.lambda_handler(
        _build_envelope(_intent_request("AMAZON.StartOverIntent"), session_attributes=_state(2)),
        None,
    )
    assert restart["sessionAttributes"]["current_index"] == 0
    assert "Starting over" in restart["response"]["outputSpeech"]["ssml"]


def test_play_video_on_video_app_device_omits_should_end_session_and_reprompt():
    playable = VideoStream(
        playable=True,
        stream_url="https://videos-cloudfront.jwpsrv.com/test/video-720p.mp4",
        provider="jw",
        article_url=VIDEOS[0].article_url,
        external_url=VIDEOS[0].article_url,
        mime_type="video/mp4",
    )
    with patch("thrasher.resolve_video_stream", return_value=playable):
        event = _build_envelope(
            _intent_request("PlayVideoIntent"),
            interfaces={"VideoApp": {}, "Alexa.Presentation.APL": {}},
            session_attributes=_state(0),
        )
        res = app.lambda_handler(event, None)

    response = res["response"]
    assert "shouldEndSession" not in response
    assert "reprompt" not in response
    directives = response["directives"]
    assert len(directives) == 1
    assert directives[0]["type"] == "VideoApp.Launch"
    assert directives[0]["videoItem"]["source"] == playable.stream_url
    assert directives[0]["videoItem"]["metadata"]["title"] == VIDEOS[0].title
    assert directives[0]["videoItem"]["metadata"]["subtitle"] == VIDEOS[0].published_date


def test_play_video_on_apl_only_device_uses_inline_video_component():
    playable = VideoStream(
        playable=True,
        stream_url="https://videos-cloudfront.jwpsrv.com/test/video-720p.mp4",
        provider="jw",
        article_url=VIDEOS[0].article_url,
        external_url=VIDEOS[0].article_url,
        mime_type="video/mp4",
    )
    with patch("thrasher.resolve_video_stream", return_value=playable):
        event = _build_envelope(
            _intent_request("PlayVideoIntent"),
            interfaces={"Alexa.Presentation.APL": {}},
            session_attributes=_state(0),
        )
        res = app.lambda_handler(event, None)

    response = res["response"]
    assert "shouldEndSession" not in response
    directives = response["directives"]
    assert len(directives) == 1
    assert directives[0]["type"] == "Alexa.Presentation.APL.RenderDocument"
    assert directives[0]["token"] == "thrasherVideoPlayerToken"
    assert directives[0]["datasources"]["video"]["streamUrl"] == playable.stream_url

    video_node = directives[0]["document"]["mainTemplate"]["items"][0]["items"][0]
    assert video_node["type"] == "Video"
    assert video_node["autoplay"] is True


def test_play_video_on_audio_only_device_returns_card_and_guidance():
    event = _build_envelope(
        _intent_request("PlayVideoIntent"),
        interfaces={},
        session_attributes=_state(0),
    )
    res = app.lambda_handler(event, None)

    ssml = res["response"]["outputSpeech"]["ssml"]
    assert "doesn't support video playback" in ssml
    assert "thrashermagazine.com" in ssml
    assert "sent the link" not in ssml
    assert "directives" not in res["response"]
    assert res["response"]["shouldEndSession"] is False
    assert res["response"]["card"]["type"] == "Standard"


def test_play_video_youtube_fallback_explains_and_sends_link():
    yt_stream = VideoStream(
        playable=False,
        stream_url=None,
        provider="youtube",
        article_url=VIDEOS[1].article_url,
        external_url="https://www.youtube.com/watch?v=XLzTsJepLb0",
    )
    with patch("thrasher.resolve_video_stream", return_value=yt_stream):
        event = _build_envelope(
            _intent_request("PlayVideoIntent"),
            interfaces={"VideoApp": {}, "Alexa.Presentation.APL": {}},
            session_attributes=_state(1),
        )
        res = app.lambda_handler(event, None)

    ssml = res["response"]["outputSpeech"]["ssml"]
    assert "hosted on YouTube" in ssml
    assert "thrashermagazine.com" in ssml
    assert "sent the link" not in ssml
    assert "https://www.youtube.com/watch?v=XLzTsJepLb0" in res["response"]["card"]["text"]
    assert res["response"]["shouldEndSession"] is False
    assert all(d["type"] != "VideoApp.Launch" for d in res["response"].get("directives", []))


def test_play_video_cold_one_shot_fetches_videos(mock_fetch):
    playable = VideoStream(
        playable=True,
        stream_url="https://videos-cloudfront.jwpsrv.com/test/latest.mp4",
        provider="jw",
        article_url=VIDEOS[0].article_url,
        mime_type="video/mp4",
    )
    with patch("thrasher.resolve_video_stream", return_value=playable):
        event = _build_envelope(
            _intent_request("PlayVideoIntent"),
            interfaces={"VideoApp": {}},
            session_attributes={},
            is_new=True,
        )
        res = app.lambda_handler(event, None)

    mock_fetch.assert_called_once()
    assert res["response"]["directives"][0]["type"] == "VideoApp.Launch"
    assert "shouldEndSession" not in res["response"]


def test_apl_user_events_handle_play_navigation_and_video_ended():
    playable = VideoStream(
        playable=True,
        stream_url="https://videos-cloudfront.jwpsrv.com/test/video.mp4",
        provider="jw",
        article_url=VIDEOS[0].article_url,
        mime_type="video/mp4",
    )
    interfaces = {"VideoApp": {}, "Alexa.Presentation.APL": {}}

    with patch("thrasher.resolve_video_stream", return_value=playable):
        play_res = app.lambda_handler(
            _build_envelope(_apl_event(["play"]), interfaces=interfaces, session_attributes=_state(0)),
            None,
        )
    assert play_res["response"]["directives"][0]["type"] == "VideoApp.Launch"
    assert "shouldEndSession" not in play_res["response"]

    next_res = app.lambda_handler(
        _build_envelope(_apl_event(["next"]), interfaces=interfaces, session_attributes=_state(0)),
        None,
    )
    assert next_res["sessionAttributes"]["current_index"] == 1

    prev_res = app.lambda_handler(
        _build_envelope(_apl_event(["previous"]), interfaces=interfaces, session_attributes=_state(2)),
        None,
    )
    assert prev_res["sessionAttributes"]["current_index"] == 1

    start_res = app.lambda_handler(
        _build_envelope(_apl_event(["start_over"]), interfaces=interfaces, session_attributes=_state(2)),
        None,
    )
    assert start_res["sessionAttributes"]["current_index"] == 0

    ended_res = app.lambda_handler(
        _build_envelope(_apl_event(["video_ended"]), interfaces=interfaces, session_attributes=_state(0)),
        None,
    )
    assert "Finished playing" in ended_res["response"]["outputSpeech"]["ssml"]
    assert ended_res["response"]["directives"][0]["type"] == "Alexa.Presentation.APL.RenderDocument"
    assert ended_res["response"]["shouldEndSession"] is False


def test_help_fallback_stop_cancel_no_and_session_ended():
    help_res = app.lambda_handler(
        _build_envelope(_intent_request("AMAZON.HelpIntent"), interfaces={"VideoApp": {}}),
        None,
    )
    assert "Say play to watch" in help_res["response"]["outputSpeech"]["ssml"]
    assert help_res["response"]["shouldEndSession"] is False

    fallback_res = app.lambda_handler(
        _build_envelope(_intent_request("AMAZON.FallbackIntent"), session_attributes=_state(1)),
        None,
    )
    assert "didn't catch that" in fallback_res["response"]["outputSpeech"]["ssml"]
    assert fallback_res["sessionAttributes"]["current_index"] == 1

    for intent_name in ["AMAZON.StopIntent", "AMAZON.CancelIntent", "AMAZON.NoIntent", "NoIntent"]:
        stop_res = app.lambda_handler(
            _build_envelope(_intent_request(intent_name), session_attributes=_state(1)),
            None,
        )
        assert stop_res["response"]["shouldEndSession"] is True

    ended = app.lambda_handler(_build_envelope(_session_ended_request()), None)
    assert "response" in ended


def test_multi_user_session_isolation(mock_fetch):
    user_a = app.lambda_handler(
        _build_envelope(
            _intent_request("AMAZON.NextIntent"),
            session_attributes=_state(1),
            user_id="USER_A",
        ),
        None,
    )
    user_b = app.lambda_handler(
        _build_envelope(_launch_request(), user_id="USER_B", is_new=True),
        None,
    )
    assert user_a["sessionAttributes"]["current_index"] == 2
    assert user_b["sessionAttributes"]["current_index"] == 0


def test_fetch_error_returns_graceful_response():
    with patch("thrasher.fetch_recent_videos", side_effect=thrasher.ThrasherFetchError("boom")):
        res = app.lambda_handler(_build_envelope(_launch_request(), is_new=True), None)
    assert "trouble reaching Thrasher Magazine" in res["response"]["outputSpeech"]["ssml"]
    assert res["response"]["shouldEndSession"] is True
