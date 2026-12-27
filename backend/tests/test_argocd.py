"""Pausing the ArgoCD Application that owns a deployment."""

from unittest.mock import MagicMock, patch

import pytest
from kubernetes.client.rest import ApiException

from src.k8s import argocd
from src.k8s.services import DeploymentNotFound, K8sClient
from src.shared.settings import settings


class FakeArgo:
    """One Application whose annotations change the way a merge patch changes them."""

    def __init__(self):
        self.app = {"metadata": {"name": "shop", "annotations": {}}}

    @property
    def annotations(self):
        return self.app["metadata"]["annotations"]

    def get_namespaced_custom_object(self, name, **_):
        assert name == "shop"
        return self.app

    def list_namespaced_custom_object(self, **_):
        return {"items": [self.app]}

    def patch_namespaced_custom_object(self, body, **_):
        for key, value in body["metadata"]["annotations"].items():
            self.annotations.pop(key, None) if value is None else self.annotations.update({key: value})


@pytest.fixture
def k8s(monkeypatch):
    monkeypatch.setattr(settings, "ARGOCD_OPTION", True)
    monkeypatch.setattr(settings, "FLUXCD_OPTION", False)
    with patch("src.k8s.services.config.load_kube_config"), patch("src.k8s.services.config.load_incluster_config"):
        client = K8sClient()
    client.apps_v1 = MagicMock()
    client.custom_api = FakeArgo()

    def deployment(name, namespace, **_):
        found = MagicMock()
        found.metadata.annotations = {argocd.TRACKING_KEY: f"shop:apps/Deployment:{namespace}/{name}"}
        return found

    client.apps_v1.read_namespaced_deployment.side_effect = deployment
    return client


def test_application_stays_paused_until_every_deployment_is_back(k8s):
    k8s.scale_down("n", "web")
    k8s.scale_down("n", "api")
    k8s.scale_up("n", "web", 1)
    assert k8s.custom_api.annotations[argocd.SKIP_KEY] == "true"
    k8s.scale_up("n", "api", 1)
    assert k8s.custom_api.annotations == {}


@pytest.mark.parametrize("fluxcd", [False, True])
def test_restoring_to_zero_replicas_still_resumes_gitops(k8s, monkeypatch, fluxcd):
    monkeypatch.setattr(settings, "FLUXCD_OPTION", fluxcd)
    found = k8s.apps_v1.read_namespaced_deployment("web", "n")
    k8s.apps_v1.read_namespaced_deployment.side_effect = lambda *_, **__: found
    k8s.scale_down("n", "web")
    assert k8s.custom_api.annotations[argocd.SKIP_KEY] == "true"
    k8s.scale_up("n", "web", 0)
    assert k8s.custom_api.annotations == {}
    assert K8sClient.FLUXCD_ANNOTATION_KEY not in found.metadata.annotations


@pytest.mark.parametrize("scale_error", [None, ApiException(status=500)])
def test_a_failed_resume_is_reported(k8s, scale_error):
    k8s.scale_down("n", "web")
    k8s.apps_v1.replace_namespaced_deployment.side_effect = scale_error
    k8s.custom_api.list_namespaced_custom_object = MagicMock(side_effect=ApiException(status=500))
    with pytest.raises(argocd.ResumeError):
        k8s.scale_up("n", "web", 1)


def test_a_pause_set_by_the_user_is_kept(k8s):
    k8s.custom_api.annotations[argocd.SKIP_KEY] = "true"
    k8s.scale_down("n", "web")
    k8s.scale_up("n", "web", 1)
    assert k8s.custom_api.annotations == {argocd.SKIP_KEY: "true"}


def test_application_is_resumed_when_the_deployment_was_deleted_while_off(k8s):
    k8s.scale_down("n", "web")
    k8s.apps_v1.read_namespaced_deployment.side_effect = ApiException(status=404)
    with pytest.raises(DeploymentNotFound):
        k8s.scale_up("n", "web", 1)
    assert k8s.custom_api.annotations == {}


def test_failed_scale_down_only_releases_its_own_entry(k8s):
    k8s.scale_down("n", "web")
    k8s.apps_v1.replace_namespaced_deployment.side_effect = ApiException(status=409)
    with pytest.raises(Exception, match="Failed to scale"):
        k8s.scale_down("n", "api")
    assert k8s.custom_api.annotations == {argocd.SKIP_KEY: "true", argocd.MARKER_KEY: '["n/web"]'}


def test_missing_permissions_do_not_stop_scaling(k8s):
    k8s.custom_api = MagicMock()
    k8s.custom_api.get_namespaced_custom_object.side_effect = ApiException(status=403)
    k8s.custom_api.list_namespaced_custom_object.side_effect = ApiException(status=403)
    k8s.scale_down("n", "web")
    k8s.scale_up("n", "web", 1)
    assert k8s.apps_v1.replace_namespaced_deployment.call_count == 2


def test_helm_instance_label_alone_does_not_pause_an_application(k8s):
    found = MagicMock()
    found.metadata.annotations = {}
    found.metadata.labels = {argocd.INSTANCE_LABEL: "shop"}
    k8s.apps_v1.read_namespaced_deployment.side_effect = None
    k8s.apps_v1.read_namespaced_deployment.return_value = found
    k8s.scale_down("n", "web")
    assert k8s.custom_api.annotations == {}
    k8s.custom_api.app["status"] = {"resources": [{"group": "apps", "kind": "Deployment", "namespace": "n", "name": "web"}]}
    k8s.scale_down("n", "web")
    assert k8s.custom_api.annotations[argocd.SKIP_KEY] == "true"
