from collections.abc import Mapping
from typing import Any

from werkzeug import Request

from dify_plugin.entities.trigger import Variables
from dify_plugin.interfaces.trigger import Event


class PullRequestReviewerUpdatedEvent(Event):
    """Handle pull request reviewer updated events."""

    def _on_event(self, request: Request, parameters: Mapping[str, Any], payload: Mapping[str, Any]) -> Variables:
        payload = request.get_json(silent=True) or {}
        
        return Variables(
            variables={
                "event_type": payload.get("eventKey", ""),
                "pullrequest": payload.get("pullRequest", {}),
                "repository": payload.get("repository", {}),
                "reviewers": payload.get("reviewers", {}),
                "raw_event": payload,
            }
        )
