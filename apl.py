"""Alexa Presentation Language (APL) documents and datasource builders."""

from __future__ import annotations

from typing import Any

from thrasher import VideoEntry

BROWSE_TOKEN = "thrasherBrowseToken"
VIDEO_PLAYER_TOKEN = "thrasherVideoPlayerToken"


def _button(label: str, on_press: dict[str, Any], primary: bool = False, when: str | None = None) -> dict[str, Any]:
    button: dict[str, Any] = {
        "type": "TouchWrapper",
        "onPress": on_press,
        "item": {
            "type": "Frame",
            "backgroundColor": "#d9232e" if primary else "#2a2a2e",
            "borderRadius": "10dp",
            "paddingLeft": "24dp",
            "paddingRight": "24dp",
            "paddingTop": "12dp",
            "paddingBottom": "12dp",
            "item": {
                "type": "Text",
                "text": label,
                "color": "#ffffff",
                "fontSize": "20dp",
                "fontWeight": "600",
                "textAlign": "center",
            },
        },
    }
    if when is not None:
        button["when"] = when
    return button


def build_browse_document() -> dict[str, Any]:
    """Return the APL 2023.2 document for browsing Thrasher Magazine videos."""
    return {
        "type": "APL",
        "version": "2023.2",
        "theme": "dark",
        "mainTemplate": {
            "parameters": ["payload"],
            "items": [
                {
                    "type": "Container",
                    "width": "100vw",
                    "height": "100vh",
                    "direction": "column",
                    "justifyContent": "spaceBetween",
                    "paddingLeft": "32dp",
                    "paddingRight": "32dp",
                    "paddingTop": "24dp",
                    "paddingBottom": "24dp",
                    "backgroundColor": "#111113",
                    "items": [
                        {
                            "type": "Container",
                            "direction": "row",
                            "justifyContent": "spaceBetween",
                            "alignItems": "center",
                            "items": [
                                {
                                    "type": "Text",
                                    "text": "THRASHER MAGAZINE",
                                    "color": "#d9232e",
                                    "fontSize": "18dp",
                                    "fontWeight": "700",
                                },
                                {
                                    "type": "Text",
                                    "text": "Video ${payload.video.indexDisplay} of ${payload.video.total}",
                                    "color": "#cccccc",
                                    "fontSize": "16dp",
                                },
                                {
                                    "type": "Text",
                                    "text": "${payload.video.publishedDate}",
                                    "color": "#999999",
                                    "fontSize": "16dp",
                                },
                            ],
                        },
                        {
                            "type": "Container",
                            "direction": "row",
                            "alignItems": "center",
                            "grow": 1,
                            "paddingTop": "16dp",
                            "paddingBottom": "16dp",
                            "items": [
                                {
                                    "type": "Image",
                                    "source": "${payload.video.imageUrl}",
                                    "width": "42%",
                                    "height": "100%",
                                    "scale": "best-fit",
                                    "borderRadius": "8dp",
                                },
                                {
                                    "type": "Container",
                                    "direction": "column",
                                    "width": "58%",
                                    "paddingLeft": "24dp",
                                    "justifyContent": "center",
                                    "items": [
                                        {
                                            "type": "Text",
                                            "text": "${payload.video.title}",
                                            "color": "#ffffff",
                                            "fontSize": "28dp",
                                            "fontWeight": "700",
                                            "maxLines": 2,
                                        },
                                        {
                                            "type": "Text",
                                            "text": "${payload.video.description}",
                                            "color": "#d4d4d8",
                                            "fontSize": "18dp",
                                            "paddingTop": "12dp",
                                            "maxLines": 4,
                                        },
                                    ],
                                },
                            ],
                        },
                        {
                            "type": "Container",
                            "direction": "row",
                            "justifyContent": "center",
                            "alignItems": "center",
                            "spacing": "16dp",
                            "items": [
                                _button(
                                    label="Previous",
                                    on_press={"type": "SendEvent", "arguments": ["previous"]},
                                    when="${payload.video.hasPrevious}",
                                ),
                                _button(
                                    label="Watch Video",
                                    on_press={"type": "SendEvent", "arguments": ["play"]},
                                    primary=True,
                                ),
                                _button(
                                    label="Next",
                                    on_press={"type": "SendEvent", "arguments": ["next"]},
                                    when="${payload.video.hasNext}",
                                ),
                            ],
                        },
                    ],
                }
            ],
        },
    }


def build_browse_datasources(video: VideoEntry, index: int, total: int) -> dict[str, Any]:
    """Build the APL datasource payload for the browse document."""
    return {
        "video": {
            "title": video.title,
            "description": video.description,
            "imageUrl": video.large_image_url or video.thumbnail_url,
            "publishedDate": video.published_date,
            "indexDisplay": index + 1,
            "total": total,
            "hasPrevious": index > 0,
            "hasNext": index + 1 < total,
        }
    }


def build_video_player_document() -> dict[str, Any]:
    """Return the APL 2023.2 inline video player fallback document."""
    return {
        "type": "APL",
        "version": "2023.2",
        "theme": "dark",
        "mainTemplate": {
            "parameters": ["payload"],
            "items": [
                {
                    "type": "Container",
                    "width": "100vw",
                    "height": "100vh",
                    "direction": "column",
                    "backgroundColor": "#000000",
                    "items": [
                        {
                            "type": "Video",
                            "id": "thrasherVideoPlayer",
                            "width": "100%",
                            "grow": 1,
                            "autoplay": True,
                            "scale": "best-fit",
                            "audioTrack": "foreground",
                            "source": "${payload.video.streamUrl}",
                            "onEnd": {
                                "type": "SendEvent",
                                "arguments": ["video_ended"],
                            },
                        },
                        {
                            "type": "Container",
                            "direction": "row",
                            "justifyContent": "spaceBetween",
                            "alignItems": "center",
                            "paddingLeft": "24dp",
                            "paddingRight": "24dp",
                            "paddingTop": "10dp",
                            "paddingBottom": "10dp",
                            "backgroundColor": "#111113",
                            "items": [
                                {
                                    "type": "Text",
                                    "text": "${payload.video.title}",
                                    "color": "#ffffff",
                                    "fontSize": "18dp",
                                    "fontWeight": "600",
                                    "maxLines": 1,
                                    "grow": 1,
                                },
                                {
                                    "type": "Container",
                                    "direction": "row",
                                    "spacing": "12dp",
                                    "items": [
                                        _button(
                                            label="Play",
                                            on_press={
                                                "type": "ControlMedia",
                                                "componentId": "thrasherVideoPlayer",
                                                "command": "play",
                                            },
                                        ),
                                        _button(
                                            label="Pause",
                                            on_press={
                                                "type": "ControlMedia",
                                                "componentId": "thrasherVideoPlayer",
                                                "command": "pause",
                                            },
                                        ),
                                        _button(
                                            label="Next Video",
                                            on_press={
                                                "type": "SendEvent",
                                                "arguments": ["next"],
                                            },
                                            primary=True,
                                        ),
                                    ],
                                },
                            ],
                        },
                    ],
                }
            ],
        },
    }


def build_video_player_datasources(video: VideoEntry, stream_url: str) -> dict[str, Any]:
    """Build the APL datasource payload for the inline video player document."""
    return {
        "video": {
            "title": video.title,
            "publishedDate": video.published_date,
            "streamUrl": stream_url,
            "posterUrl": video.large_image_url or video.thumbnail_url,
        }
    }
