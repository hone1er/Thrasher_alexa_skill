"""Thrasher Magazine Alexa skill powered by the official Alexa Skills Kit SDK for Python."""

from __future__ import annotations

import logging
from xml.sax.saxutils import escape as xml_escape

from ask_sdk_core.dispatch_components import AbstractExceptionHandler, AbstractRequestHandler
from ask_sdk_core.handler_input import HandlerInput
from ask_sdk_core.skill_builder import SkillBuilder
from ask_sdk_core.utils import is_intent_name, is_request_type
from ask_sdk_model import Response
from ask_sdk_model.interfaces.alexa.presentation.apl import RenderDocumentDirective
from ask_sdk_model.interfaces.videoapp import LaunchDirective, Metadata, VideoItem
from ask_sdk_model.ui import Image, StandardCard

import apl
import thrasher
from thrasher import VideoEntry

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

SCREEN_FOLLOW_UP = "You can say play to watch this video, or next to hear another one."
SCREEN_REPROMPT = "Say play to watch this video, next for another video, or stop to exit."
AUDIO_FOLLOW_UP = "Would you like to hear the next video?"
AUDIO_REPROMPT = "Say yes or next for another video, or stop to exit."


def sanitize_for_ssml(text: str) -> str:
    """Escape XML special characters so dynamic text is valid inside Alexa SSML."""
    return xml_escape(text or "")


def _get_supported_interfaces(handler_input: HandlerInput):
    try:
        return handler_input.request_envelope.context.system.device.supported_interfaces
    except AttributeError:
        return None


def supports_video_app(handler_input: HandlerInput) -> bool:
    interfaces = _get_supported_interfaces(handler_input)
    return bool(interfaces and getattr(interfaces, "video_app", None) is not None)


def supports_apl(handler_input: HandlerInput) -> bool:
    interfaces = _get_supported_interfaces(handler_input)
    return bool(interfaces and getattr(interfaces, "alexa_presentation_apl", None) is not None)


def supports_video_playback(handler_input: HandlerInput) -> bool:
    return supports_video_app(handler_input) or supports_apl(handler_input)


def save_session_state(
    handler_input: HandlerInput,
    videos: list[VideoEntry],
    current_index: int,
) -> None:
    session_attr = handler_input.attributes_manager.session_attributes
    session_attr["videos"] = [video.to_dict() for video in videos]
    session_attr["current_index"] = current_index


def get_session_state(
    handler_input: HandlerInput,
    refresh: bool = False,
) -> tuple[list[VideoEntry], int]:
    session_attr = handler_input.attributes_manager.session_attributes
    raw_videos = session_attr.get("videos")

    if not refresh and isinstance(raw_videos, list) and raw_videos:
        videos = [VideoEntry.from_dict(item) for item in raw_videos if isinstance(item, dict)]
        if videos:
            raw_index = session_attr.get("current_index", 0)
            try:
                index = int(raw_index)
            except (TypeError, ValueError):
                index = 0
            index = max(0, min(index, len(videos) - 1))
            save_session_state(handler_input, videos, index)
            return videos, index

    videos = thrasher.fetch_recent_videos()
    save_session_state(handler_input, videos, 0)
    return videos, 0


def build_standard_card(video: VideoEntry, extra_note: str = "") -> StandardCard:
    lines: list[str] = []
    if video.published_date:
        lines.append(video.published_date)
    if video.description:
        lines.append(video.description)
    lines.append(f"Watch online: {video.article_url}")
    if extra_note:
        lines.append(extra_note)
    return StandardCard(
        title=video.title,
        text="\n\n".join(lines),
        image=Image(
            small_image_url=video.thumbnail_url,
            large_image_url=video.large_image_url,
        ),
    )


def build_browse_response(
    handler_input: HandlerInput,
    video: VideoEntry,
    index: int,
    total: int,
    prefix: str = "",
) -> Response:
    can_play = supports_video_playback(handler_input)
    follow_up = SCREEN_FOLLOW_UP if can_play else AUDIO_FOLLOW_UP
    reprompt = SCREEN_REPROMPT if can_play else AUDIO_REPROMPT

    title_ssml = sanitize_for_ssml(video.title)
    desc_ssml = sanitize_for_ssml(video.description)
    if desc_ssml:
        speech = f"{prefix}{title_ssml}. {desc_ssml} {follow_up}"
    else:
        speech = f"{prefix}{title_ssml}. {follow_up}"

    builder = (
        handler_input.response_builder
        .speak(speech)
        .ask(reprompt)
        .set_card(build_standard_card(video))
    )

    if supports_apl(handler_input):
        builder.add_directive(
            RenderDocumentDirective(
                token=apl.BROWSE_TOKEN,
                document=apl.build_browse_document(),
                datasources=apl.build_browse_datasources(video, index, total),
            )
        )

    return builder.response


def _add_browse_apl_if_supported(
    handler_input: HandlerInput,
    video: VideoEntry,
    index: int,
    total: int,
) -> None:
    if supports_apl(handler_input):
        handler_input.response_builder.add_directive(
            RenderDocumentDirective(
                token=apl.BROWSE_TOKEN,
                document=apl.build_browse_document(),
                datasources=apl.build_browse_datasources(video, index, total),
            )
        )


def build_play_response(
    handler_input: HandlerInput,
    video: VideoEntry,
    index: int,
    total: int,
) -> Response:
    title_ssml = sanitize_for_ssml(video.title)

    if not supports_video_playback(handler_input):
        speech = (
            f"This device doesn't support video playback. "
            f"You can watch {title_ssml} on thrashermagazine.com. {AUDIO_FOLLOW_UP}"
        )
        return (
            handler_input.response_builder
            .speak(speech)
            .ask(AUDIO_REPROMPT)
            .set_card(build_standard_card(video))
            .response
        )

    stream = thrasher.resolve_video_stream(video.article_url)
    if not stream.playable or not stream.stream_url:
        extra_note = ""
        if stream.provider == "youtube":
            extra_note = f"YouTube: {stream.external_url}"
            speech = (
                f"{title_ssml} is hosted on YouTube and can't be played directly on Alexa. "
                f"You can watch it on YouTube or thrashermagazine.com. {AUDIO_FOLLOW_UP}"
            )
        elif stream.provider == "vimeo":
            extra_note = f"Vimeo: {stream.external_url}"
            speech = (
                f"{title_ssml} is hosted on Vimeo and can't be played directly on Alexa. "
                f"You can watch it on Vimeo or thrashermagazine.com. {AUDIO_FOLLOW_UP}"
            )
        else:
            speech = (
                f"Sorry, I couldn't find a playable video stream for {title_ssml}. "
                f"You can watch it on thrashermagazine.com. {AUDIO_FOLLOW_UP}"
            )

        _add_browse_apl_if_supported(handler_input, video, index, total)
        return (
            handler_input.response_builder
            .speak(speech)
            .ask(AUDIO_REPROMPT)
            .set_card(build_standard_card(video, extra_note=extra_note))
            .response
        )

    if supports_video_app(handler_input):
        # VideoApp.Launch forbids shouldEndSession (even null), reprompt, and APL/Display directives.
        directive = LaunchDirective(
            video_item=VideoItem(
                source=stream.stream_url,
                metadata=Metadata(
                    title=video.title,
                    subtitle=video.published_date or "Thrasher Magazine",
                ),
            )
        )
        return (
            handler_input.response_builder
            .speak(f"Playing {title_ssml}.")
            .add_directive(directive)
            .response
        )

    # APL-only screen device fallback: render inline Video component without opening the mic.
    directive = RenderDocumentDirective(
        token=apl.VIDEO_PLAYER_TOKEN,
        document=apl.build_video_player_document(),
        datasources=apl.build_video_player_datasources(video, stream.stream_url),
    )
    return (
        handler_input.response_builder
        .speak(f"Playing {title_ssml}.")
        .add_directive(directive)
        .response
    )


def _handle_next(handler_input: HandlerInput) -> Response:
    videos, current_index = get_session_state(handler_input)
    next_index = current_index + 1

    if next_index >= len(videos):
        last_index = len(videos) - 1
        save_session_state(handler_input, videos, last_index)
        speech = (
            f"That's all {len(videos)} of the latest videos on Thrasher Magazine. "
            "Say start over to hear them again, or stop to exit."
        )
        reprompt = "Say start over to hear the newest video again, or stop to exit."
        _add_browse_apl_if_supported(handler_input, videos[last_index], last_index, len(videos))
        return handler_input.response_builder.speak(speech).ask(reprompt).response

    save_session_state(handler_input, videos, next_index)
    return build_browse_response(handler_input, videos[next_index], next_index, len(videos))


def _handle_previous(handler_input: HandlerInput) -> Response:
    videos, current_index = get_session_state(handler_input)
    if current_index <= 0:
        save_session_state(handler_input, videos, 0)
        return build_browse_response(
            handler_input,
            videos[0],
            0,
            len(videos),
            prefix="You're already at the newest video. ",
        )

    prev_index = current_index - 1
    save_session_state(handler_input, videos, prev_index)
    return build_browse_response(handler_input, videos[prev_index], prev_index, len(videos))


def _handle_start_over(handler_input: HandlerInput) -> Response:
    videos, _ = get_session_state(handler_input)
    save_session_state(handler_input, videos, 0)
    return build_browse_response(
        handler_input,
        videos[0],
        0,
        len(videos),
        prefix="Starting over. The newest video on Thrasher Magazine is ",
    )


class LaunchRequestHandler(AbstractRequestHandler):
    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_request_type("LaunchRequest")(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        videos, index = get_session_state(handler_input, refresh=True)
        return build_browse_response(
            handler_input,
            videos[index],
            index,
            len(videos),
            prefix="The newest video on Thrasher Magazine is ",
        )


class LatestVideoIntentHandler(AbstractRequestHandler):
    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name("LatestVideoIntent")(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        videos, index = get_session_state(handler_input, refresh=True)
        return build_browse_response(
            handler_input,
            videos[index],
            index,
            len(videos),
            prefix="The newest video on Thrasher Magazine is ",
        )


class PlayVideoIntentHandler(AbstractRequestHandler):
    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name("PlayVideoIntent")(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        videos, index = get_session_state(handler_input)
        return build_play_response(handler_input, videos[index], index, len(videos))


class NextVideoIntentHandler(AbstractRequestHandler):
    def can_handle(self, handler_input: HandlerInput) -> bool:
        return (
            is_intent_name("AMAZON.YesIntent")(handler_input)
            or is_intent_name("YesIntent")(handler_input)
            or is_intent_name("AMAZON.NextIntent")(handler_input)
        )

    def handle(self, handler_input: HandlerInput) -> Response:
        return _handle_next(handler_input)


class PreviousVideoIntentHandler(AbstractRequestHandler):
    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name("AMAZON.PreviousIntent")(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        return _handle_previous(handler_input)


class RepeatVideoIntentHandler(AbstractRequestHandler):
    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name("AMAZON.RepeatIntent")(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        videos, index = get_session_state(handler_input)
        return build_browse_response(handler_input, videos[index], index, len(videos))


class StartOverIntentHandler(AbstractRequestHandler):
    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name("AMAZON.StartOverIntent")(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        return _handle_start_over(handler_input)


class AplUserEventHandler(AbstractRequestHandler):
    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_request_type("Alexa.Presentation.APL.UserEvent")(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        request = handler_input.request_envelope.request
        args = getattr(request, "arguments", None) or []
        action = str(args[0]).lower() if args else ""

        if action == "play":
            videos, index = get_session_state(handler_input)
            return build_play_response(handler_input, videos[index], index, len(videos))
        if action == "next":
            return _handle_next(handler_input)
        if action == "previous":
            return _handle_previous(handler_input)
        if action == "start_over":
            return _handle_start_over(handler_input)
        if action == "video_ended":
            videos, index = get_session_state(handler_input)
            video = videos[index]
            title_ssml = sanitize_for_ssml(video.title)
            speech = f"Finished playing {title_ssml}. Say next for another video, or stop to exit."
            reprompt = "Say next for another video, repeat to watch again, or stop to exit."
            _add_browse_apl_if_supported(handler_input, video, index, len(videos))
            return (
                handler_input.response_builder
                .speak(speech)
                .ask(reprompt)
                .set_card(build_standard_card(video))
                .response
            )

        speech = "Sorry, I didn't recognize that button action. Say next for another video, or stop to exit."
        return handler_input.response_builder.speak(speech).ask(SCREEN_REPROMPT).response


class HelpIntentHandler(AbstractRequestHandler):
    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name("AMAZON.HelpIntent")(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        if supports_video_playback(handler_input):
            speech = (
                "I can read the newest videos on Thrasher Magazine and play supported videos on your screen. "
                "Say play to watch the current video, next or previous to browse, repeat to hear it again, "
                "start over to go back to the newest upload, or stop to exit."
            )
            reprompt = SCREEN_REPROMPT
        else:
            speech = (
                "I can read the newest videos on Thrasher Magazine. "
                "Say next or previous to browse, repeat to hear the current video again, "
                "start over to go back to the newest upload, or stop to exit."
            )
            reprompt = AUDIO_REPROMPT
        return handler_input.response_builder.speak(speech).ask(reprompt).response


class CancelOrStopIntentHandler(AbstractRequestHandler):
    def can_handle(self, handler_input: HandlerInput) -> bool:
        return (
            is_intent_name("AMAZON.CancelIntent")(handler_input)
            or is_intent_name("AMAZON.StopIntent")(handler_input)
            or is_intent_name("AMAZON.NoIntent")(handler_input)
            or is_intent_name("NoIntent")(handler_input)
        )

    def handle(self, handler_input: HandlerInput) -> Response:
        return (
            handler_input.response_builder
            .speak("Okay, check back later on Thrasher Magazine.")
            .set_should_end_session(True)
            .response
        )


class FallbackIntentHandler(AbstractRequestHandler):
    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name("AMAZON.FallbackIntent")(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        if supports_video_playback(handler_input):
            speech = (
                "Sorry, I didn't catch that. You can say play to watch the current video, "
                "next, previous, repeat, start over, or stop."
            )
            reprompt = SCREEN_REPROMPT
        else:
            speech = (
                "Sorry, I didn't catch that. You can say next, previous, repeat, start over, or stop."
            )
            reprompt = AUDIO_REPROMPT
        return handler_input.response_builder.speak(speech).ask(reprompt).response


class SessionEndedRequestHandler(AbstractRequestHandler):
    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_request_type("SessionEndedRequest")(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        request = handler_input.request_envelope.request
        reason = getattr(request, "reason", None)
        error = getattr(request, "error", None)
        logger.info("Session ended: reason=%s error=%s", reason, error)
        return handler_input.response_builder.response


class CatchAllExceptionHandler(AbstractExceptionHandler):
    def can_handle(self, handler_input: HandlerInput, exception: Exception) -> bool:
        return True

    def handle(self, handler_input: HandlerInput, exception: Exception) -> Response:
        logger.exception("Unhandled exception while handling Alexa request: %s", exception)
        return (
            handler_input.response_builder
            .speak("Sorry, I had trouble reaching Thrasher Magazine right now. Please try again in a moment.")
            .set_should_end_session(True)
            .response
        )


sb = SkillBuilder()
sb.add_request_handler(LaunchRequestHandler())
sb.add_request_handler(LatestVideoIntentHandler())
sb.add_request_handler(PlayVideoIntentHandler())
sb.add_request_handler(NextVideoIntentHandler())
sb.add_request_handler(PreviousVideoIntentHandler())
sb.add_request_handler(RepeatVideoIntentHandler())
sb.add_request_handler(StartOverIntentHandler())
sb.add_request_handler(AplUserEventHandler())
sb.add_request_handler(HelpIntentHandler())
sb.add_request_handler(CancelOrStopIntentHandler())
sb.add_request_handler(FallbackIntentHandler())
sb.add_request_handler(SessionEndedRequestHandler())
sb.add_exception_handler(CatchAllExceptionHandler())

lambda_handler = sb.lambda_handler()
