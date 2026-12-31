"""Tests for the K8sClient error paths, namespace lookups and GitOps annotations."""

from unittest.mock import MagicMock, patch

import pytest
from kubernetes.client.rest import ApiException

from src.k8s import services
from src.k8s.services import DeploymentNotFound, K8sClient
from src.shared.settings import settings


@pytest.fixture
def k8s():
    with patch("src.k8s.services.config.load_kube_config"), patch("src.k8s.services.config.load_incluster_config"):
        client = K8sClient()
    client.apps_v1 = MagicMock()
    client.core_v1 = MagicMock()
    return client


def make_deployment(annotations=None, replicas=3):
    deployment = MagicMock()
    deployment.metadata.annotations = annotations
    deployment.spec.replicas = replicas
    return deployment


def test_init_uses_incluster_config_inside_cluster(monkeypatch):
    monkeypatch.setenv("KUBERNETES_SERVICE_HOST", "10.0.0.1")
    with (
        patch("src.k8s.services.config.load_incluster_config") as incluster,
        patch("src.k8s.services.config.load_kube_config") as kube,
    ):
        K8sClient()
    incluster.assert_called_once()
    kube.assert_not_called()


def test_init_survives_missing_config(monkeypatch):
    monkeypatch.delenv("KUBERNETES_SERVICE_HOST", raising=False)
    with patch("src.k8s.services.config.load_kube_config", side_effect=Exception("no kubeconfig")):
        client = K8sClient()
    assert client.apps_v1 is not None


def test_get_k8s_client_is_a_singleton(monkeypatch):
    monkeypatch.setattr(services, "k8s_client", None)
    with patch("src.k8s.services.config.load_kube_config"), patch("src.k8s.services.config.load_incluster_config"):
        first = services.get_k8s_client()
        second = services.get_k8s_client()
    assert first is second


def test_list_allowed_namespaces(k8s):
    ns = MagicMock()
    ns.metadata.name = "team-a"
    k8s.core_v1.list_namespace.return_value.items = [ns]

    assert k8s.list_allowed_namespaces("key", "value") == ["team-a"]
    k8s.core_v1.list_namespace.assert_called_once_with(label_selector="key=value", _request_timeout=10)


def test_list_allowed_namespaces_wraps_api_errors(k8s):
    k8s.core_v1.list_namespace.side_effect = ApiException(status=500)

    with pytest.raises(Exception, match="Failed to list allowed namespaces"):
        k8s.list_allowed_namespaces("key", "value")


def test_is_namespace_allowed(k8s):
    k8s.core_v1.read_namespace.return_value.metadata.labels = {"key": "value"}
    assert k8s.is_namespace_allowed("ns", "key", "value") is True

    k8s.core_v1.read_namespace.return_value.metadata.labels = None
    assert k8s.is_namespace_allowed("ns", "key", "value") is False

    k8s.core_v1.read_namespace.side_effect = ApiException(status=404)
    assert k8s.is_namespace_allowed("ns", "key", "value") is False


def test_list_deployments_defaults_missing_replicas(k8s):
    deploy = MagicMock()
    deploy.metadata.name = "web"
    deploy.metadata.namespace = "ns"
    deploy.spec.replicas = None
    deploy.status.available_replicas = None
    k8s.apps_v1.list_namespaced_deployment.return_value.items = [deploy]

    [info] = k8s.list_deployments("ns")
    assert (info.replicas, info.available_replicas) == (0, 0)


def test_list_deployments_wraps_api_errors(k8s):
    k8s.apps_v1.list_namespaced_deployment.side_effect = ApiException(status=500)

    with pytest.raises(Exception, match="Failed to list deployments"):
        k8s.list_deployments("ns")


def test_get_deployment_errors_are_wrapped(k8s):
    k8s.apps_v1.read_namespaced_deployment.side_effect = ApiException(status=404)

    with pytest.raises(Exception, match="Failed to get deployment web"):
        k8s.get_deployment("ns", "web")
    with pytest.raises(Exception, match="Failed to get replicas for deployment web"):
        k8s.get_deployment_replicas("ns", "web")


def test_scale_deployment_errors_are_wrapped(k8s):
    k8s.apps_v1.read_namespaced_deployment.return_value = make_deployment()
    k8s.apps_v1.replace_namespaced_deployment.side_effect = ApiException(status=409)

    with pytest.raises(Exception, match="Failed to scale deployment web to 0 replicas"):
        k8s.scale_down("ns", "web")


def test_scale_down_sets_gitops_annotations(k8s, monkeypatch):
    monkeypatch.setattr(settings, "FLUXCD_OPTION", True)
    monkeypatch.setattr(settings, "ARGOCD_OPTION", False)
    deployment = make_deployment(annotations={"keep": "me"})
    k8s.apps_v1.read_namespaced_deployment.return_value = deployment

    k8s.scale_down("ns", "web")

    assert deployment.spec.replicas == 0
    assert deployment.metadata.annotations == {
        "keep": "me",
        K8sClient.FLUXCD_ANNOTATION_KEY: "disabled",
    }


def test_scale_up_removes_gitops_annotations(k8s, monkeypatch):
    monkeypatch.setattr(settings, "FLUXCD_OPTION", True)
    monkeypatch.setattr(settings, "ARGOCD_OPTION", False)
    deployment = make_deployment(
        annotations={"keep": "me", K8sClient.FLUXCD_ANNOTATION_KEY: "disabled"},
        replicas=0,
    )
    k8s.apps_v1.read_namespaced_deployment.return_value = deployment

    k8s.scale_up("ns", "web", 4)

    assert deployment.spec.replicas == 4
    assert deployment.metadata.annotations == {"keep": "me"}


def test_scale_without_gitops_options_leaves_annotations(k8s, monkeypatch):
    monkeypatch.setattr(settings, "FLUXCD_OPTION", False)
    monkeypatch.setattr(settings, "ARGOCD_OPTION", False)
    deployment = make_deployment(annotations=None)
    k8s.apps_v1.read_namespaced_deployment.return_value = deployment

    k8s.scale_down("ns", "web")

    assert deployment.metadata.annotations == {}


def test_scaling_a_missing_deployment_says_so(k8s):
    k8s.apps_v1.read_namespaced_deployment.side_effect = ApiException(status=404)
    with pytest.raises(DeploymentNotFound):
        k8s.scale_up("ns", "web", 2)
