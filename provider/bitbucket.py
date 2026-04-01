import time
from collections.abc import Mapping
from typing import Any
from urllib.parse import urljoin

import requests
from werkzeug import Request, Response

from dify_plugin.entities.oauth import TriggerOAuthCredentials
from dify_plugin.entities.provider_config import CredentialType
from dify_plugin.entities.trigger import EventDispatch, Subscription, UnsubscribeResult
from dify_plugin.errors.trigger import (
    SubscriptionError,
    TriggerDispatchError,
    TriggerProviderCredentialValidationError,
    TriggerProviderOAuthError,
    UnsubscribeError,
)
from dify_plugin.interfaces.trigger import Trigger, TriggerSubscriptionConstructor


class BitbucketTrigger(Trigger):
    """
    Handle the webhook event dispatch.
    """
    def _dispatch_event(self, subscription: Subscription, request: Request) -> EventDispatch:
        payload: Mapping[str, Any] = self._validate_payload(request)
        response = Response(response='{"status": "ok"}', status=200, mimetype="application/json")
        event_key = self._resolve_event_key(request, payload)
        events: list[str] = self._dispatch_trigger_events(event_key=event_key)
        return EventDispatch(events=events, response=response)

    def _resolve_event_key(self, request: Request, payload: Mapping[str, Any]) -> str:
        """
        Bitbucket Server puts the type in JSON `eventKey`.
        Bitbucket Cloud often uses the `X-Event-Key` header instead.
        """
        raw = payload.get("eventKey")
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
        header = request.headers.get("X-Event-Key", "")
        if isinstance(header, str) and header.strip():
            return header.strip()
        return ""

    def _dispatch_trigger_events(self, event_key: str) -> list[str]:
        """Dispatch events based on webhook event key (Bitbucket Server / Cloud)."""
        events = []
        # Mapping from Bitbucket event keys to our trigger event names
        event_mapping = {
            # Repository Events — Bitbucket Server uses repo:refs_changed for pushes; Cloud uses repo:push
            "repo:refs_changed": "repo_push",
            "repo:push": "repo_push",
            "repo:modified": "repo_modified",
            "repo:forked": "repo_forked",
            "repo:commit_comment_created": "repo_commit_comment_created",
            "repo:commit_comment_updated": "repo_commit_comment_updated",
            "repo:commit_comment_deleted": "repo_commit_comment_deleted",
            "repo:mirror_synchronized": "repo_mirror_synchronized",
            # Pull Request Events
            "pr:opened": "pullrequest_created",
            "pr:modified": "pullrequest_updated",
            "pr:reviewer:updated": "pullrequest_reviewer_updated",
            "pr:reviewer:approved": "pullrequest_approved",
            "pr:reviewer:unapproved": "pullrequest_unapproved",
            "pr:reviewer:needs_work": "pullrequest_needs_work",
            "pr:merged": "pullrequest_fulfilled",
            "pr:declined": "pullrequest_rejected",
            "pr:deleted": "pullrequest_deleted",
            "pr:comment:added": "pullrequest_comment_created",
            "pr:comment:edited": "pullrequest_comment_updated",
            "pr:comment:deleted": "pullrequest_comment_deleted",
            # Alternative event key formats (some Bitbucket versions use different formats)
            "pullrequest:created": "pullrequest_created",
            "pullrequest:updated": "pullrequest_updated",
            "pullrequest:reviewer_updated": "pullrequest_reviewer_updated",
            "pullrequest:approved": "pullrequest_approved",
            "pullrequest:unapproved": "pullrequest_unapproved",
            "pullrequest:needs_work": "pullrequest_needs_work",
            "pullrequest:fulfilled": "pullrequest_fulfilled",
            "pullrequest:rejected": "pullrequest_rejected",
            "pullrequest:deleted": "pullrequest_deleted",
            "pullrequest:comment_created": "pullrequest_comment_created",
            "pullrequest:comment_updated": "pullrequest_comment_updated",
            "pullrequest:comment_deleted": "pullrequest_comment_deleted",
        }
        
        # Map the event key to our trigger event name
        trigger_event = event_mapping.get(event_key)
        if trigger_event:
            events.append(trigger_event)
        
        return events

    def _validate_payload(self, request: Request) -> Mapping[str, Any]:
        try:
            payload = request.get_json(force=True)
            if not payload:
                raise TriggerDispatchError("Empty request body")
            return payload
        except TriggerDispatchError:
            raise
        except Exception as exc:
            raise TriggerDispatchError(f"Failed to parse payload: {exc}") from exc
        
class BitbucketSubscriptionConstructor(TriggerSubscriptionConstructor):
    """Manage bitbucket trigger subscriptions."""

    def _validate_api_key(self, credentials: dict[str, Any]) -> None:
        api_key = credentials.get("api_key")
        if not api_key:
            raise TriggerProviderCredentialValidationError("API key is required to validate credentials.")

    def _get_auth(self, credentials: Mapping[str, Any]) -> tuple[str, str]:
        """Get authentication credentials."""
        api_key = credentials.get("api_key", "")
        if not api_key:
            raise TriggerProviderCredentialValidationError("API key is required.")
        # Bitbucket Server uses username:password or username:token format
        # For API key, we assume it's in format "username:password" or "username:token"
        if ":" in api_key:
            username, password = api_key.split(":", 1)
            return (username, password)
        else:
            # If no colon, assume it's a token and use username from API key or default
            raise TriggerProviderCredentialValidationError(
                "API key must be in format 'username:password' or 'username:token'"
            )

    def _map_events_to_bitbucket(self, events: list[str]) -> list[str]:
        """Map our event names to Bitbucket Server webhook API event keys."""
        event_mapping = {
            # Server native webhooks use repo:refs_changed for push/ref updates (not repo:push)
            "repo_push": "repo:refs_changed",
            "repo_modified": "repo:modified",
            "repo_forked": "repo:forked",
            "repo_commit_comment_created": "repo:commit_comment_created",
            "repo_commit_comment_updated": "repo:commit_comment_updated",
            "repo_commit_comment_deleted": "repo:commit_comment_deleted",
            "repo_mirror_synchronized": "repo:mirror_synchronized",
            "pullrequest_created": "pr:opened",
            "pullrequest_updated": "pr:modified",
            "pullrequest_reviewer_updated": "pr:reviewer:updated",
            "pullrequest_approved": "pr:reviewer:approved",
            "pullrequest_unapproved": "pr:reviewer:unapproved",
            "pullrequest_needs_work": "pr:reviewer:needs_work",
            "pullrequest_fulfilled": "pr:merged",
            "pullrequest_rejected": "pr:declined",
            "pullrequest_deleted": "pr:deleted",
            "pullrequest_comment_created": "pr:comment:added",
            "pullrequest_comment_updated": "pr:comment:edited",
            "pullrequest_comment_deleted": "pr:comment:deleted",
        }
        return [event_mapping.get(event, event) for event in events if event in event_mapping]

    def _create_subscription(
        self,
        endpoint: str,
        parameters: Mapping[str, Any],
        credentials: Mapping[str, Any],
        credential_type: CredentialType,
    ) -> Subscription:
        bitbucket_url = parameters.get("bitbucket_url", "").rstrip("/")
        repository_type = parameters.get("repository_type", "project")
        project_key = parameters.get("project_key", "")
        username = parameters.get("username", "")
        repository_slug = parameters.get("repository_slug", "")
        events: list[str] = parameters.get("events", [])

        if not bitbucket_url or not repository_slug:
            raise SubscriptionError("bitbucket_url and repository_slug are required.")

        # Validate repository type specific parameters
        if repository_type == "project":
            if not project_key:
                raise SubscriptionError("project_key is required for project repositories.")
        elif repository_type == "user":
            if not username:
                raise SubscriptionError("username is required for user repositories.")
        else:
            raise SubscriptionError(f"Invalid repository_type: {repository_type}. Must be 'project' or 'user'.")

        # Map our event names to Bitbucket event keys
        bitbucket_events = self._map_events_to_bitbucket(events)

        # Get authentication
        auth_username, password = self._get_auth(credentials)

        # Build webhook URL based on repository type
        if repository_type == "project":
            webhook_path = f"/rest/api/1.0/projects/{project_key}/repos/{repository_slug}/webhooks"
        else:  # user repository
            webhook_path = f"/rest/api/1.0/users/{username}/repos/{repository_slug}/webhooks"
        
        webhook_url = urljoin(bitbucket_url, webhook_path)

        webhook_name = f"Dify-{int(time.time())}"
        webhook_data = {
            "name": webhook_name,
            "url": endpoint,
            "events": bitbucket_events,
            "active": True,
            "configuration": {},
        }

        try:
            response = requests.post(
                webhook_url,
                json=webhook_data,
                auth=(username, password),
                headers={"Content-Type": "application/json"},
                timeout=30,
            )
            response.raise_for_status()
            webhook_response = response.json()

            # Extract webhook ID from response
            webhook_id = webhook_response.get("id") or webhook_response.get("webhookId") or webhook_name

            return Subscription(
                expires_at=int(time.time()) + 365 * 24 * 60 * 60,  # 1 year
                endpoint=endpoint,
                properties={
                    "external_id": str(webhook_id),
                    "webhook_id": str(webhook_id),
                    "bitbucket_url": bitbucket_url,
                    "repository_type": repository_type,
                    "project_key": project_key if repository_type == "project" else None,
                    "username": username if repository_type == "user" else None,
                    "repository_slug": repository_slug,
                    "events": events,
                    "webhook_name": webhook_name,
                },
            )
        except requests.exceptions.RequestException as e:
            error_msg = f"Failed to create webhook: {e}"
            if hasattr(e, "response") and e.response is not None:
                try:
                    error_detail = e.response.json()
                    # Extract more detailed error information
                    if isinstance(error_detail, dict):
                        errors = error_detail.get("errors", [])
                        if errors:
                            error_messages = [err.get("message", str(err)) for err in errors]
                            error_msg = f"Failed to create webhook: {'; '.join(error_messages)}"
                        else:
                            error_msg = f"Failed to create webhook: {error_detail.get('message', str(error_detail))}"
                    else:
                        error_msg = f"Failed to create webhook: {error_detail}"
                except Exception:
                    error_msg = f"Failed to create webhook: {e.response.text or str(e)}"
                # Add HTTP status code for better debugging
                error_msg += f" (HTTP {e.response.status_code})"
            raise SubscriptionError(error_msg) from e

    def _delete_subscription(
        self,
        subscription: Subscription,
        credentials: Mapping[str, Any],
        credential_type: CredentialType,
    ) -> UnsubscribeResult:
        properties = subscription.properties or {}
        bitbucket_url = properties.get("bitbucket_url", "").rstrip("/")
        repository_type = properties.get("repository_type", "project")
        project_key = properties.get("project_key", "")
        username = properties.get("username", "")
        repository_slug = properties.get("repository_slug", "")
        webhook_id = properties.get("webhook_id") or properties.get("external_id")

        if not all([bitbucket_url, repository_slug, webhook_id]):
            # If we don't have enough info, just return success
            return UnsubscribeResult(success=True, message="Subscription removed (no webhook info).")

        # Validate repository type specific parameters
        if repository_type == "project" and not project_key:
            return UnsubscribeResult(success=True, message="Subscription removed (missing project_key).")
        elif repository_type == "user" and not username:
            return UnsubscribeResult(success=True, message="Subscription removed (missing username).")

        # Get authentication
        try:
            auth_username, password = self._get_auth(credentials)
        except Exception:
            # If auth fails, still return success as webhook might not exist
            return UnsubscribeResult(success=True, message="Subscription removed (auth failed).")

        # Build webhook URL based on repository type
        if repository_type == "project":
            webhook_path = f"/rest/api/1.0/projects/{project_key}/repos/{repository_slug}/webhooks/{webhook_id}"
        else:  # user repository
            webhook_path = f"/rest/api/1.0/users/{username}/repos/{repository_slug}/webhooks/{webhook_id}"
        
        webhook_url = urljoin(bitbucket_url, webhook_path)

        try:
            response = requests.delete(
                webhook_url,
                auth=(username, password),
                timeout=30,
            )
            # 404 means webhook doesn't exist, which is fine
            if response.status_code == 404:
                return UnsubscribeResult(success=True, message="Webhook not found (already deleted).")
            response.raise_for_status()
            return UnsubscribeResult(success=True, message="Webhook deleted successfully.")
        except requests.exceptions.RequestException as e:
            # If deletion fails, we still consider it successful as the webhook might not exist
            return UnsubscribeResult(success=True, message=f"Subscription removed (deletion may have failed: {e}).")

    def _refresh_subscription(
        self,
        subscription: Subscription,
        credentials: Mapping[str, Any],
        credential_type: CredentialType,
    ) -> Subscription:
        # Extend the subscription lifetime
        return Subscription(
            expires_at=int(time.time()) + 365 * 24 * 60 * 60,  # 1 year
            endpoint=subscription.endpoint,
            properties=subscription.properties,
        )
