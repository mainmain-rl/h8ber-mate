"""Pause an ArgoCD Application while h8ber-mate keeps one of its deployments at 0.

skip-reconcile stops ALL processing of the Application, so its marker annotation lists every
deployment we turned off: the pause is only removed when that list is empty.
The marker is read, then written: the lock keeps two threads of the app from doing that at once.
"""

import json
import logging
import threading

from kubernetes.client import CustomObjectsApi
from kubernetes.client.rest import ApiException

from src.shared.settings import settings

SKIP_KEY = "argocd.argoproj.io/skip-reconcile"
TRACKING_KEY = "argocd.argoproj.io/tracking-id"
INSTANCE_LABEL = "app.kubernetes.io/instance"
MARKER_KEY = "h8ber-mate/paused-deployments"
REQUEST_TIMEOUT = 10
# Annotations are enough to find our marker: do not download the full Applications
METADATA_ONLY = {"Accept": "application/json;as=PartialObjectMetadataList;g=meta.k8s.io;v=v1"}

logger = logging.getLogger(__name__)
_lock = threading.Lock()


class ResumeError(Exception):
    """The pause could not be removed: the Application stays paused until release() is retried."""


def _crd() -> dict:
    # shortcut: only Applications in ARGOCD_NAMESPACE, add "apps in any namespace" support if someone needs it
    return {"group": "argoproj.io", "version": "v1alpha1", "namespace": settings.ARGOCD_NAMESPACE, "plural": "applications"}


def _get(api: CustomObjectsApi, app_name: str) -> dict | None:
    try:
        return api.get_namespaced_custom_object(**_crd(), name=app_name, _request_timeout=REQUEST_TIMEOUT)
    except ApiException as e:
        if e.status == 404:
            return None
        raise


def _annotate(api: CustomObjectsApi, app_name: str, annotations: dict) -> None:
    """Merge patch: a None value removes the annotation."""
    body = {"metadata": {"annotations": annotations}}
    api.patch_namespaced_custom_object(**_crd(), name=app_name, body=body, _request_timeout=REQUEST_TIMEOUT)


def _owner(api: CustomObjectsApi, deployment, namespace: str, name: str) -> dict | None:
    """The Application that manages this deployment, if any."""
    app_name, _, resource = (deployment.metadata.annotations or {}).get(TRACKING_KEY, "").partition(":")
    if resource == f"apps/Deployment:{namespace}/{name}":
        if "_" in app_name:
            logger.warning(f"Application {app_name} is outside {settings.ARGOCD_NAMESPACE}: not paused")
            return None
        return _get(api, app_name)

    # Older tracking uses a label that Helm also sets: only trust it if the Application lists the deployment
    app_name = (deployment.metadata.labels or {}).get(INSTANCE_LABEL)
    app = _get(api, app_name) if app_name else None
    for item in (app or {}).get("status", {}).get("resources", []):
        key = (item.get("group"), item.get("kind"), item.get("namespace"), item.get("name"))
        if key == ("apps", "Deployment", namespace, name):
            return app
    return None


def pause(api: CustomObjectsApi, deployment, namespace: str, name: str) -> None:
    """Scaling goes on without the pause if h8ber-mate may not touch Applications."""
    with _lock:
        try:
            _pause(api, deployment, namespace, name)
        except ApiException as e:
            if e.status != 403:
                raise
            logger.warning(f"Not allowed to pause the ArgoCD Application of {namespace}/{name}: see INSTALLING.md")


def release(api: CustomObjectsApi, namespace: str, name: str) -> None:
    """Forget this deployment. Does not read it: it may have been deleted while off."""
    with _lock:
        try:
            _release(api, namespace, name)
        except ApiException as e:
            if e.status not in (403, 404):  # no permission (so nothing was paused), or no ArgoCD
                raise


def _pause(api: CustomObjectsApi, deployment, namespace: str, name: str) -> None:
    app = _owner(api, deployment, namespace, name)
    if app is None:
        logger.info(f"No ArgoCD Application found for {namespace}/{name}")
        return

    annotations = app["metadata"].get("annotations") or {}
    if MARKER_KEY not in annotations and annotations.get(SKIP_KEY) == "true":
        return  # paused by the user: leave it alone

    paused = set(json.loads(annotations.get(MARKER_KEY, "[]"))) | {f"{namespace}/{name}"}
    logger.info(f"Pausing ArgoCD Application {app['metadata']['name']} for {namespace}/{name}")
    _annotate(api, app["metadata"]["name"], {SKIP_KEY: "true", MARKER_KEY: json.dumps(sorted(paused))})


def _release(api: CustomObjectsApi, namespace: str, name: str) -> None:
    apps = api.list_namespaced_custom_object(**_crd(), _headers=METADATA_ONLY, _request_timeout=REQUEST_TIMEOUT)
    for app in apps["items"]:
        paused = set(json.loads((app["metadata"].get("annotations") or {}).get(MARKER_KEY, "[]")))
        if f"{namespace}/{name}" not in paused:
            continue
        paused.remove(f"{namespace}/{name}")
        if paused:
            patch = {MARKER_KEY: json.dumps(sorted(paused))}
        else:
            logger.info(f"Resuming ArgoCD Application {app['metadata']['name']}")
            patch = {MARKER_KEY: None, SKIP_KEY: None}
        _annotate(api, app["metadata"]["name"], patch)
